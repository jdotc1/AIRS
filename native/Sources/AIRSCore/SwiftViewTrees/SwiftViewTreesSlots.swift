/// Contract 8.10: where the value of an initializer's result goes, as far as one flow over the function that holds
/// the call shows it. Nothing is executed. What the contract does not name gives nothing known.
struct SwiftViewTreeSlots {
    /// The helper that reads a concrete type from a mangled name: its first words, `nil` where it calls the runtime.
    static let helpers: [[UInt32?]] = [
        """
        d100c3ff a9027bfd 910083fd f90007e0 f9000be1 f9400008 f81f83a8 92400108 f1000508 54000160 14000001 f85f83a8 \
        aa0803e0 f90003e0 b40000c8 14000001 f94003e0 a9427bfd 9100c3ff d65f03c0 f9400be8 f9400109 9360fd21 8b29c100 \
        d2800003 aa0303e2 BL f94007e9 aa0003e8 f9000128 f90003e0 17fffff1
        """,
        """
        a9be4ff4 a9017bfd 910043fd aa0003f3 f9400000 92400008 f100001f fa401900 54000120 f9400029 9360fd28 8b29c020 \
        aa0803e1 d2800002 d2800003 BL f9000260 a9417bfd a8c24ff4 d65f03c0
        """,
        """
        a9be4ff4 a9017bfd 910043fd aa0003f3 f9400000 b4000040 36000120 f9400029 9360fd28 8b29c020 aa0803e1 d2800002 \
        d2800003 BL f9000260 a9417bfd a8c24ff4 d65f03c0
        """,
        """
        d503237f a9be4ff4 a9017bfd 910043fd aa0003f3 f9400000 92400008 f100001f fa401900 54000120 f9400029 9360fd28 \
        8b29c020 aa0803e1 d2800002 d2800003 BL f9000260 a9417bfd a8c24ff4 d65f0fff
        """,
    ].map { $0.split(separator: " ").map { UInt32($0, radix: 16) } }

    /// The runtime functions that a list names, with the registers from x0 that each takes.
    static let runtime: [String: Int] = [
        "swift_getTupleTypeMetadata": 6, "swift_getTupleTypeMetadata2": 5, "swift_getTupleTypeMetadata3": 6,
        "swift_getOpaqueTypeMetadata2": 4, "swift_getOpaqueTypeConformance2": 3, "swift_getWitnessTable": 3,
        "swift_getForeignTypeMetadata": 2, "swift_getSingletonMetadata": 2, "swift_getAssociatedTypeWitness": 5,
        "swift_getTypeByMangledNameInContext2": 4, "swift_getTypeByMangledNameInContextInMetadataState2": 5,
        "swift_getKeyPath": 2, "swift_getObjectType": 1, "swift_getEnumCaseMultiPayload": 2,
        "swift_storeEnumTagMultiPayload": 3, "swift_allocObject": 3, "swift_deallocObject": 3,
        "swift_setDeallocating": 1, "swift_initStackObject": 2, "swift_allocBox": 1, "swift_projectBox": 1,
        "swift_beginAccess": 4, "swift_endAccess": 1, "swift_once": 3, "swift_slowAlloc": 2, "swift_slowDealloc": 3,
        "memcpy": 3, "memmove": 3, "memset": 3, "bzero": 2,
        "$s7SwiftUI18LocalizedStringKeyV13stringLiteralACSS_tcfC": 2,  // LocalizedStringKey(stringLiteral:)
    ]
    /// The imported functions, besides the tuple ones and accessors, that give metadata in x0.
    static let givesMetadata: Set = [
        "swift_getOpaqueTypeMetadata2", "swift_getForeignTypeMetadata", "swift_getSingletonMetadata",
        "swift_getGenericMetadata", "swift_getTypeByMangledNameInContext2",
        "swift_getTypeByMangledNameInContextInMetadataState2",
    ]
    static let releases: Set = ["swift_release", "objc_release", "swift_unknownObjectRelease",
                                        "swift_bridgeObjectRelease"]
    static let retains: Set = ["swift_retain", "objc_retain", "swift_unknownObjectRetain",
                                       "swift_bridgeObjectRetain"]
    static let stackProbe = "chkstk_darwin"
    /// The imports whose length is constant where a callee is listed by it: the register that holds the length.
    static let sizedLengths: [String: Int] = ["memcpy": 2, "memmove": 2, "memset": 2, "bzero": 1]
    static let received = [0, 1, 2, 3, 4, 5, 6, 7, 8, 20]

    /// An imported type metadata accessor: its request and at most three arguments, or a pointer to them.
    static func isAccessorImport(_ name: String) -> Bool {
        name.utf8.starts(with: "$s".utf8) && name.utf8.reversed().starts(with: "aM".utf8)
    }

    /// Where a call goes: an address, or the symbol of a bound slot.
    enum Target {
        case address(UInt64?)
        case symbol(String)
    }
    static let modifiers = Set(SwiftViewTreeModifiers.table.split(separator: "\n").map {
        String($0.drop { $0 == " " })
    })
    static let initializers = Set(SwiftViewTreeInitializers.table.split(separator: "\n").compactMap {
        $0.split(separator: " ").first.map(String.init)
    })

    /// The metadata of one type: its name when it is read, else the call that gives it.
    enum Key: Hashable {
        case name(SMBytes)
        case call(UInt64)
    }

    enum Region: Hashable {
        case result
        case frame
        case dynamic(UInt64)
    }

    /// A 32-bit word loaded at constant `at` from metadata.
    struct Loaded: Hashable {
        let metadata: Key
        let at: Int64
    }

    struct Address: Hashable {
        var region: Region
        var constant: Int64
        var offsets: [Loaded] = []

        func moved(_ by: Int64) -> Address {
            var next = self
            next.constant &+= by
            return next
        }

        static func lowest(_ region: Region) -> Address { Address(region: region, constant: .min) }

        func adding(_ offset: Loaded) -> Address {
            var next = self
            next.offsets.append(offset)
            next.offsets.sort { ($0.at, String(describing: $0.metadata)) < ($1.at, String(describing: $1.metadata)) }
            return next
        }

        func without(_ position: Int) -> Address {
            var next = self
            next.offsets.remove(at: position)
            return next
        }

        /// Whether `width` bytes from here overlap the first 8 bytes at `other`.
        func overlaps(_ width: Int64, _ other: Address) -> Bool {
            region == other.region && offsets == other.offsets && constant < other.constant &+ 8
                && other.constant < constant &+ width
        }
    }

    enum Value: Hashable {
        case address(Address)
        case constant(UInt64)
        case metadata(Key)
        case table(Key)
        case witness(Key, Int64)
        case offset(Loaded)
        /// A lost address: one of these, at most one of each region, or something else. The lowest address of a
        /// region stands for the whole region.
        case lost(Set<Address>)
        /// The word of a bound import slot that nothing writes after binding: the symbol.
        case imported(SMBytes)
    }

    /// The address of a value, or every one that a lost address may be.
    static func named(_ value: Value?) -> [Address] {
        switch value {
        case .address(let address): [address]
        case .lost(let addresses): Array(addresses)
        default: []
        }
    }

    /// What is left of these values when it is not known which one stands somewhere.
    static func lost(_ values: [Value?]) -> Value? {
        var held: [Region: Address] = [:]
        for address in values.flatMap(named) {
            held[address.region] = held[address.region].map { $0 == address ? $0 : .lowest(address.region) } ?? address
        }
        return held.isEmpty ? nil : .lost(Set(held.values))
    }

    /// A lost address that is moved by a constant, or by an amount that is not known.
    static func moved(_ value: Value?, _ by: Int64?) -> Value? {
        guard case .lost(let addresses) = value else { return value }
        return .lost(Set(addresses.map { address in
            guard let by else { return .lowest(address.region) }
            return address.constant == .min ? address : address.moved(by)
        }))
    }

    struct Live: Equatable {
        let place: UInt64
        var path: [String] = []
        var moved: UInt64
    }

    struct Base: Hashable {
        let metadata: Key
        let call: UInt64
    }

    struct State: Equatable {
        var registers = [Value?](repeating: nil, count: 31)
        var stack: Value? = .address(Address(region: .frame, constant: 0))
        var cells: [Address: Value] = [:]
        /// Regions whose address went into a word that is not modelled: no value of them counts.
        var unsafe: Set<Region> = []
        var live: [Address: Live] = [:]
        var bases: [Address: Base] = [:]
        /// The tuple bases in the order in which they were formed.
        var baseOrder: [Address] = []

        mutating func setBase(_ address: Address, _ base: Base) {
            if bases[address] == nil { baseOrder.append(address) }
            bases[address] = base
        }
        var spent: Set<Address> = []
        var written: Set<Address> = []
        var dirty = false
        /// The call that last gave each metadata.
        var calls: [Key: UInt64] = [:]
        // Contract 8.12 only: the places whose call ran, those whose value was lost, and the consumptions.
        var made: Set<UInt64> = []
        var gone: Set<UInt64> = []
        var taken: Set<Taken> = []

        init() { registers[8] = .address(Address(region: .result, constant: 0)) }
    }

    /// What a consumption notes for a place.
    struct Point: Hashable {
        let at: UInt64
        let base: Base
        let element: Int
        let path: [String]
        let moved: UInt64
    }

    struct Exit {
        let value: Live?
    }

    /// What one row states.
    enum Outcome {
        case slot(SMJSON, [String])
        case result(SMJSON, [String])
        case unknown(String)
    }

    struct Declined: Error { let reason: String }

    let program: SDProgram
    let stubs: [UInt64: String]
    /// The accessors of the image that are listed: the registers from x0 that each takes.
    var accessors: [UInt64: Int] = [:]

    // What one function's flow gathers.
    var function: UInt64 = 0
    var places = Set<UInt64>()
    var proofs: [UInt64: (proof: String, elements: [String]?, count: Int?)] = [:]
    var loads: [Loaded: UInt64] = [:]
    var reasons: [UInt64: Set<String>] = [:]
    var points: [UInt64: [Point]] = [:]
    var exits: [Exit] = []
    /// Contract 8.12: whether this is the flow with one state for each kind of path, what it has lost since the
    /// block began, and what its exits say of each place.
    var pathFlow = false
    var fallen = Set<UInt64>()
    var ends: [UInt64: Set<PathEnd>] = [:]
    var regions = Set<UInt64>()
    var final = false
    /// What the bodies that are being read have saved: each place and the address that stands there.
    var saved: [(place: Address, value: Address)] = []
    var saving = false
    var receiving: SwiftViewTreeReceives
    /// What the callee at hand receives, nil for all.
    var takes: SwiftViewTreeReceives.Takes?
    /// Whether the callee at hand is a function of the image, called by its address.
    var direct = false
    /// Names given for addresses of mangled names in place of those of the image, for hand-written programs.
    var givenNames: [UInt64: String] = [:]
    /// The places whose initializer is not listed.
    var unknownPlaces = Set<UInt64>()
    /// Per function: whether every `BR` of it leaves with a closed frame.
    var tails: [Int: Bool] = [:]
    /// The addresses that the pointer slots hold, read when a `BR` first asks.
    var pointed: [UInt64]?
    var importedSlots: [UInt64: String?] = [:]

    init(program: SDProgram, stubs: [UInt64: String], types: [SwiftMetadataType]) {
        self.program = program
        self.stubs = stubs
        receiving = SwiftViewTreeReceives(program: program, stubs: stubs)
        var shared = Set<UInt64>()
        for type in types {
            guard let accessor = type.accessor else { continue }
            var listed = 1
            if type.flags & 0x80 != 0 {
                // Another generic kind, or a parameter that is no type, is not listed.
                guard type.kind == "struct" || type.kind == "enum", let generic = type.generic,
                      generic.parameters.allSatisfy({ $0.kind == "type" }),
                      !generic.requirements.contains(where: \.pack) else { continue }
                let count = generic.parameters.filter(\.key).count + generic.requirements.filter(\.key).count
                listed = count <= 3 ? count + 1 : 2
            }
            if accessors.updateValue(listed, forKey: accessor) != nil { shared.insert(accessor) }
        }
        for accessor in shared { accessors[accessor] = nil }
    }

    // MARK: The rows

    /// Gives every `action` and `closure` row from `mark` on one of `slot`, `result` and `slotUnknown`.
    static func apply(to result: inout SwiftViewTrees, from mark: Int, program: SDProgram, stubs: [UInt64: String],
                      types: [SwiftMetadataType], _ resolver: inout SMResolver) throws {
        var rows: [UInt64: [(row: Int, place: UInt64)]] = [:]
        var order: [UInt64] = []
        for index in mark..<result.rows.count {
            try resolver.work.add(1)
            let row = result.rows[index]
            guard row.kind == "action" || row.kind == "closure" else { continue }
            func address(_ prefix: String) -> UInt64? {
                row.evidence.first { SMBytes.begins($0, prefix) }.flatMap { UInt64($0.dropFirst(prefix.count), radix: 16) }
            }
            guard let call = address("call:0x"), let function = address("function:0x") else { continue }
            if address("through:0x") != nil {
                result.rows[index].flow = ("slotUnknown", .string("sharedTail"))
                continue
            }
            if rows[function] == nil { order.append(function) }
            rows[function, default: []].append((index, call))
        }
        var flow = SwiftViewTreeSlots(program: program, stubs: stubs, types: types)
        for function in order {
            try Task.checkCancellation()
            // An initializer that the table does not list is not known to write its result to x8.
            var places: [UInt64: Bool] = [:]
            for entry in rows[function] ?? [] {
                let symbol = result.rows[entry.row].evidence.first { SMBytes.begins($0, "symbol:") }
                places[entry.place] = symbol.map { initializers.contains(SMBytes.ascii(String(decoding: $0.utf8.dropFirst(7), as: UTF8.self))) } ?? false
            }
            let outcomes = try flow.read(function, places, &resolver)
            var claims: [UInt64: (SMJSON, [String])]??
            for entry in rows[function] ?? [] {
                var row = result.rows[entry.row]
                var evidence: [String] = []
                switch outcomes[entry.place] ?? .unknown("notATupleElement") {
                case .slot(let value, let found): row.flow = ("slot", value); evidence = found
                case .result(let value, let found): row.flow = ("result", value); evidence = found
                case .unknown(let reason):
                    row.flowDetail = reason
                    let stated = ["functionNotRead", "flowLimit"].contains(reason) ? reason : "notProven"
                    row.flow = ("slotUnknown", .string(stated))
                    if stated == "notProven" {  // contract 8.12 reads again what 8.10 leaves unproven
                        if claims == nil { claims = .some(try flow.readPaths(function, places, &resolver)) }
                        if let claim = claims??[entry.place] {
                            row.flow = ("slot", claim.0)
                            row.flowDetail = nil
                            evidence = claim.1
                        }
                    }
                }
                row.evidence.insert(contentsOf: evidence,
                                    at: row.evidence.firstIndex(of: "sharedFunction") ?? row.evidence.count)
                result.rows[entry.row] = row
            }
        }
    }

    // MARK: The graph

    mutating func read(_ start: UInt64, _ listed: [UInt64: Bool],
                               _ resolver: inout SMResolver) throws -> [UInt64: Outcome] {
        reset(start, listed)
        do {
            try run(&resolver)
        } catch let declined as Declined {
            return listed.mapValues { _ in .unknown(declined.reason) }
        }
        var outcomes: [UInt64: Outcome] = [:]
        for place in listed.keys {
            try resolver.work.add(1 + (points[place]?.count ?? 0) + exits.count)
            outcomes[place] = outcome(place)
        }
        return outcomes
    }

    mutating func reset(_ start: UInt64, _ listed: [UInt64: Bool]) {
        function = start
        places = Set(listed.keys)
        unknownPlaces = Set(listed.filter { !$0.value }.keys)
        takes = nil
        saved = []
        (proofs, loads, reasons, points, exits, regions, final) = ([:], [:], [:], [:], [], [], false)
        for (place, known) in listed where !known { reasons[place] = ["resultNotFollowed"] }
    }

    struct Graph {
        let body: SDBody
        let starts: [Int]
        /// The position behind the block that starts at each leader.
        let ends: [Int: Int]
    }

    /// The blocks of F; nil when it has no words.
    mutating func graph(_ resolver: inout SMResolver) throws -> Graph? {
        guard let index = program.function(at: function) else { throw Declined(reason: "functionNotRead") }
        let body = program.body(index)
        let count = body.instructions.count
        if count > 16_384 { throw Declined(reason: "flowLimit") }
        if count == 0 { return nil }
        try resolver.work.add(count)

        func inside(_ position: Int) -> Int? {
            body.instructions[position].effect?.target.flatMap { body.index(of: $0) }
        }
        let closed = try body.instructions.contains { $0.effect?.kind == .branchRegister && !$0.isData }
            && closedTail(index, body, &resolver)
        var reached = [Bool](repeating: false, count: count)
        var pending = [0]
        while let position = pending.popLast() {
            if position >= count || reached[position] { continue }
            try resolver.work.add(1)
            reached[position] = true
            let instruction = body.instructions[position]
            if instruction.isData { continue }
            switch instruction.effect?.kind {
            case .branch: if let target = inside(position) { pending.append(target) }
            case .branchIf: pending.append(position + 1); if let target = inside(position) { pending.append(target) }
            case .branchRegister: if !closed { throw Declined(reason: "functionNotRead") }
            case .return, .trap: break
            default: pending.append(position + 1)
            }
        }
        for (position, instruction) in body.instructions.enumerated() where !reached[position] {
            let word = instruction.word
            if !instruction.isData && word != 0xd503_201f && word & 0xffe0_001f != 0xd420_0000 {
                throw Declined(reason: "functionNotRead")
            }
        }

        var leaders: Set<Int> = [0]
        for (position, instruction) in body.instructions.enumerated() {
            if instruction.isData { leaders.insert(position + 1); continue }
            switch instruction.effect?.kind {
            case .branch, .branchIf:
                leaders.insert(position + 1)
                if let target = inside(position) { leaders.insert(target) }
            case .return, .trap, .branchRegister: leaders.insert(position + 1)
            default: break
            }
        }
        let starts = leaders.filter { $0 < count }.sorted()
        var ends: [Int: Int] = [:]
        for (place, start) in starts.enumerated() { ends[start] = place + 1 < starts.count ? starts[place + 1] : count }
        return Graph(body: body, starts: starts, ends: ends)
    }

    mutating func run(_ resolver: inout SMResolver) throws {
        guard let graph = try graph(&resolver) else { return }
        let (body, starts, ends) = (graph.body, graph.starts, graph.ends)

        var states: [Int: State] = [0: State()]
        var queue = [0], next = 0, listed: Set<Int> = [0]
        var evaluated: [Int: Int] = [:]
        while next < queue.count {
            let block = queue[next]
            next += 1
            if next & 15 == 0 { try Task.checkCancellation() }
            listed.remove(block)
            evaluated[block, default: 0] += 1
            if evaluated[block, default: 0] > 16 { throw Declined(reason: "flowLimit") }
            var state = states[block]!
            for successor in try evaluate(body, block..<ends[block]!, &state, &resolver) {
                var merged = state
                if let held = states[successor] {
                    try resolver.work.add(values: 1 + held.cells.count + held.live.count + held.written.count)
                    merged = meet(held, state)
                    if merged == held { continue }
                }
                states[successor] = merged
                if listed.insert(successor).inserted { queue.append(successor) }
            }
        }
        final = true
        for block in starts {
            guard var state = states[block] else { continue }
            _ = try evaluate(body, block..<ends[block]!, &state, &resolver)
        }
    }

    /// One block; the positions that the state goes on to.
    mutating func evaluate(_ body: SDBody, _ range: Range<Int>, _ state: inout State,
                                   _ resolver: inout SMResolver) throws -> [Int] {
        for position in range {
            try resolver.work.add(values: 1 + state.live.count + state.bases.count)
            let instruction = body.instructions[position]
            if instruction.isData { return [] }
            let address = body.address(position)
            let kind = instruction.effect?.kind
            let target = instruction.effect?.target
            let inner = target.flatMap { body.index(of: $0) }
            switch kind {
            case .call, .callRegister:
                try call(instruction, at: address, site: address, level: 0, &state, &resolver)
            case .branch:
                if let inner { return [inner] }
                let held = state.registers[8] == .address(Address(region: .result, constant: 0))
                try call(instruction, at: address, site: address, level: 0, &state, &resolver)
                try leave(at: address, held, &state, &resolver)
                return []
            case .branchIf:
                if inner == nil {  // that side is a final `B`
                    var side = state
                    let held = side.registers[8] == .address(Address(region: .result, constant: 0))
                    try call(instruction, at: address, site: address, level: 0, &side, &resolver)
                    try leave(at: address, held, &side, &resolver)
                }
                if position + 1 == body.instructions.count { try runsOn(&state, &resolver) }
                return (inner.map { [$0] } ?? [])
                    + (position + 1 < body.instructions.count ? [position + 1] : [])
            case .return:
                try leave(at: address, true, &state, &resolver)
                return []
            case .branchRegister:  // a tail call
                let held = state.registers[8] == .address(Address(region: .result, constant: 0))
                try indirect(instruction, at: address, site: address, level: 0, &state, &resolver)
                try leave(at: address, held, &state, &resolver)
                return []
            case .trap: return []
            default:
                try step(instruction, at: address, &state, &resolver)
            }
        }
        if range.upperBound < body.instructions.count { return [range.upperBound] }
        let last = body.instructions[range.upperBound - 1].effect?.kind
        if last != .call && last != .callRegister { try runsOn(&state, &resolver) }
        return []
    }

    /// F runs on into the next function: an exit without a result.
    mutating func runsOn(_ state: inout State, _ resolver: inout SMResolver) throws {
        if pathFlow { try judge(&state, nil, &resolver) }
        if final { exits.append(Exit(value: nil)) }
    }

    mutating func leave(at word: UInt64, _ tuples: Bool, _ state: inout State,
                                _ resolver: inout SMResolver) throws {
        if tuples {
            for base in state.baseOrder where base.region == .result {
                try consume(base, at: word, &state, &resolver)
            }
        }
        guard final || pathFlow else { return }
        let start = Address(region: .result, constant: 0)
        let value = state.bases[start] == nil && !state.dirty ? state.live[start] : nil
        if pathFlow { try judge(&state, value, &resolver) } else { exits.append(Exit(value: value)) }
    }

    mutating func meet(_ held: State, _ other: State) -> State {
        var merged = held
        for register in 0..<31 where held.registers[register] != other.registers[register] {
            merged.registers[register] = Self.lost([held.registers[register], other.registers[register]])
        }
        if held.stack != other.stack { merged.stack = Self.lost([held.stack, other.stack]) }
        for cell in Set(held.cells.keys).union(other.cells.keys) where held.cells[cell] != other.cells[cell] {
            merged.cells[cell] = Self.lost([held.cells[cell], other.cells[cell]])
        }
        merged.live = [:]
        for (address, value) in held.live {
            if let second = other.live[address], second.place == value.place, second.path == value.path {
                var kept = value
                kept.moved = min(value.moved, second.moved)
                merged.live[address] = kept
            } else {
                note(value.place, "unlikeOnPaths")
            }
        }
        for (address, value) in other.live where merged.live[address]?.place != value.place {
            note(value.place, "unlikeOnPaths")
        }
        for address in other.baseOrder {
            guard let base = other.bases[address] else { continue }
            if let known = merged.bases[address] {
                if known.metadata != base.metadata { merged.spent.insert(address) }  // two tuples at one address
                if base.call < known.call { merged.bases[address] = base }
            } else {
                merged.setBase(address, base)
            }
        }
        merged.spent.formUnion(other.spent)
        merged.unsafe.formUnion(other.unsafe)
        merged.written.formUnion(other.written)
        merged.dirty = held.dirty || other.dirty
        merged.calls.merge(other.calls) { min($0, $1) }
        return merged
    }

    // MARK: Values that move

    mutating func note(_ place: UInt64, _ reason: String) {
        reasons[place, default: []].insert(reason)
        if pathFlow { fallen.insert(place) }
    }

    mutating func lose(_ address: Address, _ reason: String?, _ state: inout State) {
        guard let value = state.live.removeValue(forKey: address) else { return }
        if let reason { note(value.place, reason) }
    }

    /// Every live value and cell of a region is gone: a callee can read or write them.
    mutating func use(_ region: Region, _ received: [Address], _ state: inout State) {
        for address in state.live.keys where address.region == region { lose(address, "usedByCall", &state) }
        for address in received where address.region == region { spoil(address, &state) }
    }

    /// An address and every saved address that whoever has it can reach: those at or above it in its region.
    func reached(_ address: Address) -> [Address] {
        var found = [address], seen: Set<Address> = [address], next = 0
        while next < found.count {
            for one in saved
            where one.place.region == found[next].region && found[next].constant <= one.place.constant
                && seen.insert(one.value).inserted {
                found.append(one.value)
            }
            next += 1
        }
        return found
    }

    /// An address went to where the flow does not follow it: every value of its region is gone.
    mutating func outlive(_ address: Address, _ state: inout State) {
        for one in reached(address) {
            for held in state.live.keys where held.region == one.region { lose(held, "usedByCall", &state) }
            if one.region == .result { state.dirty = true }
        }
    }

    /// The cells of a region at or above an address that a call may write read as nothing from here on, and as a
    /// lost address where one stood. A cell whose loaded offsets differ counts as above.
    mutating func spoil(_ address: Address, _ state: inout State) {
        for (cell, value) in state.cells
        where cell.region == address.region && (cell.offsets != address.offsets || cell.constant >= address.constant) {
            state.cells[cell] = Self.lost([value])
        }
    }

    /// An address is where the flow does not follow it: its region is unsafe until it is made again.
    mutating func escape(_ value: Value?, _ state: inout State) {
        for one in Self.named(value).flatMap(reached) {
            state.unsafe.insert(one.region)
            for held in state.live.keys where held.region == one.region { lose(held, "usedByCall", &state) }
        }
    }

    /// An unsafe region makes unsafe every region that an address in one of its cells points to.
    mutating func close(_ state: inout State) {
        while !state.unsafe.isEmpty {
            let more = state.cells.filter { cell, value in
                state.unsafe.contains(cell.region)
                    && Self.named(value).contains { !state.unsafe.contains($0.region) }
            }
            if more.isEmpty { return }
            for value in more.values { escape(value, &state) }
        }
    }

    /// Something is stored through a lost address: anywhere in its regions.
    mutating func storeSomewhere(_ base: Value?, _ state: inout State) {
        guard case .lost(let addresses) = base else { return }
        for one in addresses.map({ Address.lowest($0.region) }) {
            outlive(one, &state)
            spoil(one, &state)
        }
    }

    /// What a load of 8 bytes through a lost address finds.
    func held(through value: Value?, _ offset: Int64, _ state: State) -> Value? {
        guard case .lost(let addresses) = value else { return nil }
        return Self.lost(addresses.flatMap { address in
            address.constant == .min
                ? state.cells.filter { $0.key.region == address.region }.map { Optional($0.value) }
                : [state.cells[address.moved(offset)]]
        })
    }

    /// A whole value, of the type `copied` when that is known, is written at `address`: every other value that may
    /// lie inside it is gone. The first element of a tuple does not reach the others.
    mutating func cover(_ address: Address, _ copied: Value?, _ state: inout State) {
        var first: Key?
        if let base = state.bases[address], let name = proofs[base.call]?.elements?.first,
           case .metadata(let key) = copied, text(key).map({ SMBytes.same($0, name) }) == true { first = base.metadata }
        for held in state.live.keys where held != address && held.region == address.region
            && !(held.offsets == address.offsets && held.constant < address.constant) {
            var more = held.offsets
            let inside = address.offsets.allSatisfy { offset in
                guard let at = more.firstIndex(of: offset) else { return false }
                more.remove(at: at)
                return true
            }
            if !inside { continue }
            if let first, more.contains(where: { $0.metadata == first && $0.at >= 0x30 && ($0.at - 0x20) % 16 == 0 }) {
                continue
            }
            lose(held, "writtenOver", &state)
        }
    }

    func element(_ address: Address, _ state: State) -> (base: Address, element: Int)? {
        if state.bases[address] != nil { return (address, 0) }
        for (position, offset) in address.offsets.enumerated()
        where offset.at >= 0x30 && (offset.at - 0x20) % 16 == 0 {
            let base = address.without(position), element = Int((offset.at - 0x20) / 16)
            if let known = state.bases[base], known.metadata == offset.metadata, within(element, known) {
                return (base, element)
            }
        }
        return nil
    }

    /// Whether a tuple whose number of elements is known has element `element`.
    func within(_ element: Int, _ base: Base) -> Bool {
        proofs[base.call]?.count.map { element < $0 } ?? true
    }

    /// `width` bytes are written at `address`; a call leaves the cells for later calls to receive.
    mutating func write(_ address: Address, _ width: Int64, byCall: Bool = false, _ state: inout State,
                                _ resolver: inout SMResolver) throws {
        try resolver.work.add(values: 1 + state.live.count + state.cells.count + state.bases.count)
        for held in state.live.keys where address.overlaps(width, held) { lose(held, "writtenOver", &state) }
        if byCall {
            spoil(address, &state)
        } else {
            for (cell, value) in state.cells where address.overlaps(width, cell) {
                // A cell that is only partly written can still lead there.
                let whole = address.constant <= cell.constant && cell.constant &+ 8 <= address.constant &+ width
                state.cells[cell] = whole ? nil : Self.lost([value])
            }
        }
        if address.region == .result && !beside(state, address) { state.dirty = true }
        mark(address, width, &state)
    }

    /// Notes which first elements of the tuple bases a write of `width` bytes reaches.
    mutating func mark(_ address: Address, _ width: Int64, _ state: inout State) {
        for base in state.bases.keys where base.region == address.region {
            var first = base
            if address.offsets != base.offsets {
                let extra = address.offsets.filter { !base.offsets.contains($0) }
                guard address.offsets.count == base.offsets.count + 1, extra.count == 1,
                      extra[0].metadata == state.bases[base]?.metadata, extra[0].at >= 0x30,
                      (extra[0].at - 0x20) % 16 == 0 else { continue }
                first = base.adding(extra[0])
                if let known = state.bases[base], !within(Int((extra[0].at - 0x20) / 16), known),
                   address.constant <= first.constant && first.constant < address.constant &+ width {
                    state.spent.insert(base)
                }
            }
            guard address.constant <= first.constant && first.constant < address.constant &+ width else { continue }
            if !state.written.insert(first).inserted { state.spent.insert(base) }
        }
    }

    mutating func arrive(_ value: Live, at address: Address, copied: Value? = nil, _ state: inout State,
                                 _ resolver: inout SMResolver) throws {
        let dirty = state.dirty
        cover(address, copied, &state)
        try write(address, 8, byCall: true, &state, &resolver)
        // The value at the start of the result region is the result; one at another place of it is something else.
        if address == Address(region: .result, constant: 0) { state.dirty = dirty }
        if state.unsafe.contains(address.region) { return note(value.place, "usedByCall") }
        state.live[address] = value
        if state.live.count > 1024 { throw Declined(reason: "flowLimit") }
    }

    mutating func consume(_ base: Address, at word: UInt64, _ state: inout State,
                                  _ resolver: inout SMResolver) throws {
        guard let known = state.bases[base] else { return }
        try resolver.work.add(values: 1 + state.live.count)
        let spent = state.spent.contains(base)
        if pathFlow && spent {  // removed and not recorded: where it went is not known
            for (address, value) in state.live where element(address, state)?.base == base {
                state.gone.insert(value.place)
            }
        }
        // At the place of another tuple that was not consumed: built into it.
        let built = state.live.keys.filter {
            $0 != base && state.bases[$0] != nil && !state.spent.contains($0) && element($0, state)?.base == base
        }
        for address in built { lose(address, "notATupleElement", &state) }
        for (address, value) in state.live {
            guard let found = element(address, state), found.base == base else { continue }
            state.live[address] = nil
            if pathFlow && !spent {
                state.taken.insert(Taken(place: value.place, point: Point(at: word, base: known, element: found.element,
                                                                          path: value.path, moved: value.moved)))
            }
            if final && !spent {
                points[value.place, default: []].append(Point(at: word, base: known, element: found.element,
                                                              path: value.path, moved: value.moved))
            }
        }
        state.spent.insert(base)
    }

    // MARK: Calls

    /// The addresses in `registers`, and for a callee on no list those in the 8 cells at `sp`.
    /// With `made`, the address in x8 is where the callee makes its result: that one write leaves the result region
    /// clean, whatever the callee receives.
    mutating func receive(_ registers: [Int], stack: Bool, made: Address? = nil, _ state: inout State,
                          _ resolver: inout SMResolver) throws {
        var registers = registers, stack = stack, reach = SwiftViewTreeReceives.unbounded
        // A callee on no list, where what it receives is known.
        if stack, let takes {
            registers = registers.filter { takes.registers >> UInt32($0) & 1 != 0 }
            stack = takes.reach > 0
            reach = takes.reach
        }
        if made != nil { registers.removeAll { $0 == 8 } }
        var found: [Address] = registers.flatMap { Self.named(state.registers[$0]) }
        if stack, case .lost = state.stack {
            for slot in 0..<8 where Int64(slot * 8) < reach {
                found += Self.named(held(through: state.stack, Int64(slot * 8), state))
            }
        }
        if stack, case .address(let top) = state.stack {
            for slot in 0..<8 where Int64(slot * 8) < reach {
                let cell = top.moved(Int64(slot * 8))
                // The body loads it back: no callee owns it as an argument.
                if !direct && cell.region != .frame && saved.contains(where: { $0.place == cell }) { continue }
                found += Self.named(state.cells[cell])
                for one in saved where one.place == cell { found.append(one.value) }
            }
        }
        var own: Int?
        if let made {
            own = found.count
            found.append(made)
        }
        try receipt(found, made: own, &state, &resolver)
    }

    /// The saved addresses that whoever is given `address` is given too, for a word that receives no other.
    mutating func given(_ value: Value?, _ state: inout State, _ resolver: inout SMResolver) throws {
        guard case .address(let address) = value else { return }
        try receipt(Array(reached(address).dropFirst()), &state, &resolver)
    }

    mutating func receipt(_ received: [Address], made: Int? = nil, _ state: inout State,
                          _ resolver: inout SMResolver) throws {
        var found = received
        var lowest: [Region: Int64] = [:]
        var all = Set<Address>()
        var next = 0
        while next < found.count {
            let address = found[next]
            // An address of the result region marks it dirty, the callee's own result apart.
            if address.region == .result, made.map({ next != $0 && (next < $0 || address != found[$0]) }) ?? true {
                state.dirty = true
            }
            next += 1
            try resolver.work.add(values: 1 + state.cells.count)
            all.insert(address)
            for one in saved where one.place.region == address.region && address.constant <= one.place.constant
                && !all.contains(one.value) {
                found.append(one.value)
            }
            if let known = lowest[address.region], known <= address.constant { continue }
            lowest[address.region] = address.constant
            if address.region == .frame {
                for (cell, value) in state.cells
                where cell.region == .frame && cell.constant >= address.constant {
                    found += Self.named(value)
                }
            }
        }
        for region in lowest.keys {
            use(region, Array(all), &state)
        }
    }

    /// Consumes the tuples that a listed callee is given with their metadata.
    mutating func take(_ registers: Int, at site: UInt64, _ state: inout State,
                               _ resolver: inout SMResolver) throws {
        let given = state.registers[0..<registers]
        for value in given {
            guard case .address(let address) = value, let base = state.bases[address],
                  given.contains(.metadata(base.metadata)) else { continue }
            try consume(address, at: site, &state, &resolver)
        }
    }

    mutating func listed(_ registers: Int, at site: UInt64, _ state: inout State,
                                 _ resolver: inout SMResolver) throws {
        try take(registers, at: site, &state, &resolver)
        try receive(Array(0..<registers), stack: false, &state, &resolver)
    }

    mutating func unlisted(_ state: inout State, _ resolver: inout SMResolver) throws {
        try receive(Self.received, stack: true, &state, &resolver)
    }

    func forget(_ state: inout State) {
        for register in 0...18 { state.registers[register] = nil }
        state.registers[30] = nil
        // A caller passes null in x21 to a callee that can throw.
        if state.registers[21] == .constant(0) { state.registers[21] = nil }
    }

    /// What the function `index` receives and loses beside that, when the flow does not read it through (§8.5). One
    /// that can write its caller's frame receives the address in `sp`.
    mutating func notReadThrough(_ index: Int, _ state: inout State,
                                 _ resolver: inout SMResolver) throws {
        let lost = try program.viewLosses(index, &resolver.work)
        var given = lost.frame ? Self.named(state.stack) : []
        for register in 19...29 where lost.received >> UInt32(register) & 1 != 0 {
            given += Self.named(state.registers[register])
        }
        if !given.isEmpty { try receipt(given, &state, &resolver) }
        for register in 19...28 where lost.registers >> UInt32(register) & 1 != 0 { state.registers[register] = nil }
    }

    /// The symbol of a bound import slot that nothing writes after binding.
    mutating func importedSlot(_ slot: UInt64, _ resolver: inout SMResolver) throws -> String? {
        if let known = importedSlots[slot] { return known }
        try resolver.work.add(64)
        var found: String?
        if let index = resolver.image.segmentIndex(slot), resolver.image.segments.indices.contains(index) {
            let segment = resolver.image.segments[index].name
            if segment == Array("__DATA_CONST".utf8) || segment == Array("__AUTH_CONST".utf8) {
                do {
                    if case .symbol(let name) = try resolver.resolve(slot) { found = name }
                } catch is SMDeclined {}
            }
        }
        importedSlots[slot] = found
        return found
    }

    /// Every `BR` of the function leaves it with a closed frame, and the function is closed inside.
    mutating func closedTail(_ index: Int, _ body: SDBody, _ resolver: inout SMResolver) throws -> Bool {
        if let known = tails[index] { return known }
        if pointed == nil {
            let slots = try resolver.pointers.slots(&resolver.work)
            var found: [UInt64] = []
            for slot in slots {
                try resolver.work.add(values: 1)
                do {
                    if case .local(let target) = try resolver.resolve(slot) { found.append(target) }
                } catch is SMDeclined {}
            }
            pointed = found
        }
        var closed = try SwiftViewTreeClosedTail.proven(body, pointed ?? [], &resolver.work)
        if closed { closed = try !program.returnBecomesValue(index, &resolver.work) }
        tails[index] = closed
        return closed
    }

    mutating func metadata(_ key: Key, at site: UInt64, proof: String, elements: [String]?, count: Int? = nil,
                                   _ state: inout State) {
        state.registers[0] = .metadata(key)
        state.calls[key] = site
        proofs[site] = (proof, elements, count ?? elements.flatMap { $0.isEmpty ? nil : $0.count })
    }

    /// The call by the word at `address`; `site` is the call of F that it stands under.
    mutating func call(_ instruction: SDBody.Instruction, at address: UInt64, site: UInt64, level: Int,
                       _ state: inout State, _ resolver: inout SMResolver) throws {
        try resolver.work.add(1)
        if instruction.effect?.kind == .callRegister {
            return try indirect(instruction, at: address, site: site, level: level, &state, &resolver)
        }
        try call(.address(instruction.effect?.target), at: address, site: site, level: level, &state, &resolver)
    }

    mutating func call(_ target: Target, at address: UInt64, site: UInt64, level: Int,
                       _ state: inout State, _ resolver: inout SMResolver) throws {
        defer { close(&state) }
        // A path that runs a place twice states nothing of it.
        if pathFlow && level == 0 && places.contains(address) {
            if !state.made.insert(address).inserted { state.gone.insert(address) }
        }
        var name: String?
        var direct: UInt64?
        switch target {
        case .symbol(let symbol): name = symbol
        case .address(let to):
            direct = to
            name = to.flatMap { stubs[$0] }
        }
        name = name.map(SMBytes.bare)
        if name == Self.stackProbe {  // it keeps every other register and writes nothing at or above SP
            for register in [9, 16, 17, 30] { state.registers[register] = nil }
            return
        }
        let own = name == nil && direct.flatMap { program.function(at: $0) } != nil
        var found: SwiftViewTreeReceives.Takes?
        if own, let direct {
            found = try receiving.of(direct, &resolver.work)
        } else if let name, Self.isAccessorImport(name) {
            found = .init(registers: 0xf, reach: 0)
        } else if let name, Self.runtime[SMBytes.ascii(name)] == nil,
                    SwiftViewTreeThinSelf.symbols.contains(SMBytes.ascii(name)) {
            found = .init(registers: SwiftViewTreeReceives.arguments & ~(1 << 20), reach: SwiftViewTreeReceives.unbounded)
        }
        if let name, !places.contains(address), try sized(name, &state, &resolver) { return }
        var kept: [(register: Int, value: Value)] = []
        if own, let found {
            for register in 0..<8 where found.registers >> UInt32(register) & 1 == 0 {
                if let value = state.registers[register], !Self.named(value).isEmpty { kept.append((register, value)) }
            }
        }
        let outer = takes, around = self.direct
        takes = found
        self.direct = own
        let readThrough: Bool
        do {
            defer { (takes, self.direct) = (outer, around) }
            readThrough = try called(direct, name, at: address, site: site, level: level, &state, &resolver)
        }
        if !readThrough {  // what the callee does not receive can come back: `pass(p) -> p`
            for (register, value) in kept where state.registers[register] == nil {
                state.registers[register] = Self.lost([value])
            }
        }
    }

    /// Is the callee read through, so that what came back is all that did?
    mutating func called(_ target: UInt64?, _ name: String?, at address: UInt64, site: UInt64, level: Int,
                         _ state: inout State, _ resolver: inout SMResolver) throws -> Bool {
        if places.contains(address) {
            // Nobody knows that the result of an initializer on no list goes to x8.
            if !unknownPlaces.contains(address) {
                try place(address, &state, &resolver)
                return false
            }
            try unlisted(&state, &resolver)
            forget(&state)
            return false
        }
        if let name {
            try imported(name, at: address, site: site, &state, &resolver)
            return false
        }
        if let target, let index = program.function(at: target) {
            if try isHelper(program.body(index), &resolver) {
                try helper(at: address, site: site, &state, &resolver)
                try notReadThrough(index, &state, &resolver)
                return false
            }
            if let accessor = accessors[target] {
                try listed(accessor, at: site, &state, &resolver)
                forget(&state)
                metadata(.call(address), at: address, proof: "accessor", elements: nil, &state)
                try notReadThrough(index, &state, &resolver)
                return false
            }
            if level < 3, try through(program.body(index), site: site, level: level, &state, &resolver) {
                return true
            }
            try unlisted(&state, &resolver)
            forget(&state)
            try notReadThrough(index, &state, &resolver)
            return false
        }
        try unlisted(&state, &resolver)
        forget(&state)
        return false
    }

    /// Does the straight run move `sp` by an amount that is not known, and is `sp` then proven to be back at its
    /// entry value at the end? Back means by way of `x29`: set from `sp` after the caller's was stored.
    static func stackPointer(of body: SDBody) -> (unknown: Bool, back: Bool) {
        var sp: Int64? = 0, fp: Int64?  // from the `sp` at the entry
        var kept = false, written = false, unknown = false
        for instruction in body.instructions {
            guard let effect = instruction.effect else { continue }
            if effect.kind == .return || effect.kind == .branch { break }
            let value = effect.kind == .add ? effect.value.map { Int64(bitPattern: $0) } : nil
            func moved(_ base: Int64?, by step: Int64) -> Int64? {
                guard let base else { return nil }
                let sum = base.addingReportingOverflow(step)
                return sum.overflow ? nil : sum.partialValue
            }
            switch effect.kind {
            case .load, .store, .update:
                let first = effect.registerCount >= 1 && effect.firstRegister == 29
                let second = effect.registerCount >= 2 && effect.secondRegister == 29
                if effect.kind == .store, effect.rn == 31, effect.width == 8, !effect.vector, first || second,
                   !written {
                    kept = true
                }
                if effect.rn == 31, effect.step != 0 { sp = effect.step.flatMap { moved(sp, by: Int64($0)) } }
            default:
                if effect.writesSP {
                    if let value, effect.rd == 31, effect.rn == 29 || effect.rn == 31 {
                        sp = moved(effect.rn == 31 ? sp : fp, by: value)
                    } else {
                        sp = nil
                        unknown = true
                    }
                    continue
                }
            }
            if effect.writes & 1 << 29 != 0 {
                written = true
                fp = effect.rn == 31 && kept ? value.flatMap { moved(sp, by: $0) } : nil
            }
        }
        return (unknown, unknown && sp == 0)
    }

    /// What a reading notes beside its state. A reading that is given up happened on no path, so all of it is put
    /// back with the state.
    private struct Notes {
        let proofs: [UInt64: (proof: String, elements: [String]?, count: Int?)]
        let loads: [Loaded: UInt64]
        let reasons: [UInt64: Set<String>]
        let points: [UInt64: [Point]]
        let exits: [Exit]
        let regions: Set<UInt64>
        let fallen: Set<UInt64>
        let ends: [UInt64: Set<PathEnd>]
    }

    private var notes: Notes {
        get {
            Notes(proofs: proofs, loads: loads, reasons: reasons, points: points, exits: exits, regions: regions,
                  fallen: fallen, ends: ends)
        }
        set {
            (proofs, loads, reasons, points) = (newValue.proofs, newValue.loads, newValue.reasons, newValue.points)
            (exits, regions) = (newValue.exits, newValue.regions)
            (fallen, ends) = (newValue.fallen, newValue.ends)
        }
    }

    /// One straight run to its first `RET` or `B` out of the function; what stands behind that word is not run.
    func straight(_ body: SDBody) -> Bool {
        for instruction in body.instructions {
            if instruction.isData { return false }
            switch instruction.effect?.kind {
            case .return: return true
            case .branch: return instruction.effect?.target.flatMap { body.index(of: $0) } == nil
            case .branchIf, .branchRegister, .trap: return false
            default: continue
            }
        }
        return false
    }

    /// §8.4.2: outlined code, a straight run. It is tried on a copy of the state, and counts when every word of it
    /// can be followed; otherwise nothing of the trial stays.
    mutating func through(_ body: SDBody, site: UInt64, level: Int, _ state: inout State,
                          _ resolver: inout SMResolver) throws -> Bool {
        try resolver.work.add(body.instructions.count)
        // Nothing that a proven run does to `sp` is seen from outside: it is a callee on no list.
        let pointer = Self.stackPointer(of: body)
        if pointer.back || !straight(body) { return false }
        let held = notes
        var followed = false
        var trial = state
        trial.registers[30] = nil
        // What the body receives says nothing of what the calls inside it are given.
        let around = (takes, direct)
        (takes, direct) = (nil, false)
        defer { (takes, direct) = around }
        let saves = Self.saves(body), outer = saved
        defer {
            saved = outer
            saving = false
            if !followed { notes = held }
        }
        for (position, inner) in body.instructions.enumerated() {
            let kind = inner.effect?.kind
            if kind == .return { break }
            do {
                if kind == .branch {
                    try call(inner, at: body.address(position), site: site, level: level + 1, &trial, &resolver)
                    break
                }
                if kind == .call || kind == .callRegister {
                    try call(inner, at: body.address(position), site: site, level: level + 1, &trial, &resolver)
                } else {
                    // Saved only below the `sp` that the body was entered with.
                    if saves.contains(position), let effect = inner.effect, let offset = effect.offset,
                       case .address(let top) = state.stack, case .address(let stack) = trial.stack {
                        let at = stack.moved(Int64(offset))
                        saving = at.region == top.region && at.offsets == top.offsets
                            && at.constant &+ 8 * Int64(effect.registerCount) <= top.constant
                    }
                    try step(inner, at: body.address(position), &trial, &resolver)
                    saving = false
                }
            } catch let declined as Declined {
                if declined.reason == "flowLimit" { throw declined }
                return false
            }
        }
        followed = true
        state = trial
        if pointer.unknown { state.stack = nil }  // it can leave `sp` moved
        return true
    }

    func isHelper(_ body: SDBody, _ resolver: inout SMResolver) throws -> Bool {
        try resolver.work.add(64)
        return Self.helpers.contains { words in
            body.instructions.count >= words.count && words.enumerated().allSatisfy { position, word in
                let instruction = body.instructions[position]
                if instruction.isData { return false }
                if let word { return instruction.word == word }
                guard instruction.word & 0xfc00_0000 == 0x9400_0000, let target = instruction.effect?.target
                else { return false }
                return stubs[target].map { SMBytes.begins(SMBytes.bare($0), "swift_getTypeByMangledNameInContext") } ?? false
            }
        }
    }

    mutating func helper(at address: UInt64, site: UInt64, _ state: inout State,
                         _ resolver: inout SMResolver) throws {
        var text: String?
        if case .constant(let held) = state.registers[1] { text = try name(held, &resolver) }
        if case .address = state.registers[1] { text = nil }
        try listed(2, at: site, &state, &resolver)
        forget(&state)
        var elements: [String]?
        if let text, SMBytes.begins(text, "("), case .tuple(let parts) = SwiftTypeText.parsed(text).type {
            elements = parts.map { ($0.label.map { $0 + ": " } ?? "") + $0.type.text }
        }
        metadata(text.map { Key.name(SMBytes($0)) } ?? .call(address), at: address, proof: "mangledName", elements: elements, &state)
    }

    /// The name that the signed 32-bit word at `address` leads to.
    func name(_ address: UInt64, _ resolver: inout SMResolver) throws -> String? {
        if let given = givenNames[address] { return given }
        guard let word = program.number(address, 4) else { return nil }
        let name = address &+ UInt64(bitPattern: Int64(Int32(bitPattern: UInt32(truncatingIfNeeded: word))))
        do {
            return try resolver.typeRef(name).text
        } catch is SMDeclined {
            return nil
        }
    }

    func text(_ key: Key) -> String? {
        if case .name(let text) = key { return text.string }
        return nil
    }

    mutating func imported(_ name: String, at address: UInt64, site: UInt64, _ state: inout State,
                           _ resolver: inout SMResolver) throws {
        if Self.modifiers.contains(SMBytes.ascii(name)) {
            // An inner tuple under a modifier: no element of it leaves.
            if case .address(let base) = state.registers[20], state.bases[base] != nil {
                loseElements(base, &state)
                state.live[base] = nil
            }
            if let value = heldAt(20, state), case .address(let destination) = state.registers[8],
               case .address(let source) = state.registers[20] {
                state.live[source] = nil
                try given(state.registers[8], &state, &resolver)
                try given(state.registers[20], &state, &resolver)
                try receive([0, 1, 2, 3, 4, 5, 6, 7], stack: true, &state, &resolver)
                forget(&state)
                var moved = value
                moved.path.append("modifier:" + name)
                moved.moved = address
                return try arrive(moved, at: destination, &state, &resolver)
            }
            try unlisted(&state, &resolver)
            return forget(&state)
        }
        if name == "swift_storeEnumTagMultiPayload" && onlyPayloadCases(state.registers[1], state) {
            // A payload case: only the tag is stored, behind the payload of the value at x0.
            if case .address(let value) = state.registers[0] {
                if value.region == .result && value != Address(region: .result, constant: 0) { state.dirty = true }
            } else {
                try listed(3, at: site, &state, &resolver)
            }
            return forget(&state)
        }
        if Self.releases.contains(name) { return forget(&state) }
        if Self.retains.contains(name) {
            let kept = state.registers[0]
            forget(&state)
            state.registers[0] = kept
            return
        }
        // The element names of a tuple of 2 or 3 are read before the registers are gone.
        var elements: [String]?
        var arity: Int?
        if name == "swift_getTupleTypeMetadata", case .constant(let flags) = state.registers[1] {
            arity = Int(flags & 0xffff)
        }
        let count = name == "swift_getTupleTypeMetadata2" ? 2 : name == "swift_getTupleTypeMetadata3" ? 3 : 0
        if count > 0 {
            let names = (1...count).compactMap { register -> String? in
                if case .metadata(let key) = state.registers[register] { return text(key) }
                return nil
            }
            if names.count == count { elements = names }
        }
        if let registers = Self.runtime[SMBytes.ascii(name)] {
            try listed(registers, at: site, &state, &resolver)
        } else {
            try unlisted(&state, &resolver)
        }
        forget(&state)
        if name == "swift_getTupleTypeMetadata" || count > 0 {
            let key = elements.map { Key.name(SMBytes("(" + $0.joined(separator: ", ") + ")")) } ?? .call(address)
            metadata(key, at: address, proof: "tupleCall", elements: elements ?? [], count: count > 0 ? count : arity,
                     &state)
        } else if Self.givesMetadata.contains(SMBytes.ascii(name)) || SMBytes.begins(name, "$s") && SMBytes.ends(name, "Ma") {
            metadata(.call(address), at: address, proof: "call", elements: nil, &state)
        }
    }

    /// Is the metadata that of `_ConditionalContent<...>.Storage`, which has no case without a payload? Every tag
    /// that can be stored in it is then a payload case.
    func onlyPayloadCases(_ value: Value?, _ state: State) -> Bool {
        let head = "SwiftUI._ConditionalContent<"
        guard case .metadata(let key) = value, let name = text(key),
              SMBytes.begins(name, head) else { return false }
        var depth = 1, previous: UInt8 = 0
        var rest = name.utf8.dropFirst(head.utf8.count)
        while let character = rest.first {
            if character == UInt8(ascii: "<") {
                depth += 1
            } else if character == UInt8(ascii: ">") && previous != UInt8(ascii: "-") {  // not a function's arrow
                depth -= 1
                if depth == 0 { return rest.elementsEqual(">.Storage".utf8) }
            }
            previous = character
            rest = rest.dropFirst()
        }
        return false
    }

    func heldAt(_ register: Int, _ state: State) -> Live? {
        if case .address(let address) = state.registers[register] { return state.live[address] }
        return nil
    }

    /// The call that gives the place's value.
    mutating func place(_ address: UInt64, _ state: inout State, _ resolver: inout SMResolver) throws {
        for (held, value) in state.live where value.place == address { state.live[held] = nil }
        let result = state.registers[8]
        // What the initializer writes at the start of the result region is the value: a fresh region.
        var made: Address?
        if result == .address(Address(region: .result, constant: 0)) {
            made = Address(region: .result, constant: 0)
            state.dirty = false
        }
        try receive(Self.received, stack: true, made: made, &state, &resolver)
        forget(&state)
        guard case .address(let start) = result else { return note(address, "resultNotFollowed") }
        try arrive(Live(place: address, moved: address), at: start, &state, &resolver)
    }

    /// `BLR` and its authenticated forms: the value witnesses, else a callee on no list.
    mutating func indirect(_ instruction: SDBody.Instruction, at address: UInt64, site: UInt64, level: Int,
                           _ state: inout State, _ resolver: inout SMResolver) throws {
        let before = pathFlow ? Set(state.live.values.map(\.place)) : []
        defer {
            close(&state)
            if pathFlow { vanished(&state, before) }
        }
        let register = Int(instruction.word >> 5 & 31)
        if register < 31 {
            if case .constant(let to) = state.registers[register], program.function(at: to) != nil {
                return try call(.address(to), at: site, site: site, level: level, &state, &resolver)
            }
            if case .imported(let symbol) = state.registers[register] {
                return try call(.symbol(symbol.string), at: site, site: site, level: level, &state, &resolver)
            }
        }
        guard register < 31, case .witness(let metadata, let slot) = state.registers[register] else {
            try unlisted(&state, &resolver)
            return forget(&state)
        }
        let first = state.registers[0], second = state.registers[1], third = state.registers[2]
        if [0x8, 0x10, 0x18, 0x20, 0x28].contains(slot) {
            try given(first, &state, &resolver)
            if slot != 0x8, case .address = first { try given(second, &state, &resolver) }
            // Through a lost address anything in its regions can be read or written.
            if slot == 0x8, case .lost = first { try receive([0], stack: false, &state, &resolver) }
            if slot != 0x8, case .lost = second { try receive([1], stack: false, &state, &resolver) }
        }
        switch slot {
        case 0x8:
            if case .address(let value) = first {
                spoil(value, &state)
                lose(value, nil, &state)
                if state.bases[value]?.metadata == metadata && second == .metadata(metadata) {
                    for held in state.live.keys where element(held, state)?.base == value { lose(held, nil, &state) }
                    state.spent.insert(value)
                }
            }
            forget(&state)
        case 0x10, 0x18, 0x20, 0x28:
            // A destination that is no address: a callee on no list.
            guard case .address(let destination) = first else {
                try unlisted(&state, &resolver)
                forget(&state)
                if case .lost = first { state.registers[0] = first }
                return
            }
            var tuple = false
            if case .address(let source) = second { innerTuple(source, third, &state) }
            if case .address(let source) = second, let base = state.bases[source],
               case .metadata(let given) = third {
                tuple = wholeTuple(base, given)
                if tuple { try consume(source, at: site, &state, &resolver) }
            }
            do {
                var value: Live?
                if !tuple, case .address(let source) = second {
                    value = state.live[source]
                    if slot >= 0x20 {
                        state.live[source] = nil
                        if state.bases[source] != nil { state.spent.insert(source) }
                    }
                }
                if var value {
                    value.moved = address
                    try arrive(value, at: destination, copied: third, &state, &resolver)
                } else {
                    cover(destination, third, &state)
                    try write(destination, 8, byCall: true, &state, &resolver)
                }
            }
            forget(&state)
            state.registers[0] = first
        case 0x38 where second == .constant(0):  // storeEnumTagSinglePayload of the payload case
            forget(&state)
        case 0x30, 0x38:
            try listed(slot == 0x30 ? 3 : 4, at: site, &state, &resolver)
            forget(&state)
        default:
            try unlisted(&state, &resolver)
            forget(&state)
        }
    }

    // MARK: Words

    static func signed(_ value: UInt32, _ bits: UInt32) -> Int64 {
        let number = Int64(value & ((1 << bits) - 1))
        return number >= 1 << (bits - 1) ? number - (1 << bits) : number
    }

    /// One word that is no branch and no call.
    mutating func step(_ instruction: SDBody.Instruction, at address: UInt64, _ state: inout State,
                               _ resolver: inout SMResolver) throws {
        defer { close(&state) }
        let word = instruction.word
        if word & 0xffff_f01f == 0xd503_201f || Self.isPrefetch(word) { return }  // hints
        if word & 0xffff_c000 == 0xdac1_0000 && word >> 10 & 63 <= 17 { return }  // signing, authentication
        let rd = Int(word & 31), rn = Int(word >> 5 & 31), rm = Int(word >> 16 & 31)
        let wide = word >> 31 == 1
        func read(_ register: Int) -> Value? { register == 31 ? nil : state.registers[register] }
        func write(_ value: Value?) { if rd != 31 { state.registers[rd] = value } }

        /// Register 31 as a source that is `sp`.
        func held(_ register: Int) -> Value? { register == 31 ? state.stack : state.registers[register] }

        // ADD and SUB of 64 bits with a lost address give one of the same regions.
        let immediateForm = word & 0x9f80_0000 == 0x9100_0000, extendedForm = word & 0x9f20_0000 == 0x8b20_0000
        if immediateForm || word & 0x9f00_0000 == 0x8b00_0000 {
            let toStack = (immediateForm || extendedForm) && word >> 29 & 1 == 0
            let first = immediateForm || extendedForm ? held(rn) : read(rn)
            let second = immediateForm ? nil : read(rm)
            var buffer = false  // the SUB that makes a dynamic region
            if case .address(let from) = first, from.region != .result {
                buffer = Self.makesBuffer(word)
            }
            var isLost = false
            for value in [first, second] { if case .lost = value { isLost = true } }
            if isLost && !buffer && (rd != 31 || toStack) {
                let immediate = Int64(word >> 10 & 0xfff) << (word >> 22 & 1 == 1 ? 12 : 0)
                let left = Self.moved(Self.lost([first, second]),
                                      immediateForm ? (word >> 30 & 1 == 1 ? -immediate : immediate) : nil)
                if rd != 31 { state.registers[rd] = left } else { state.stack = left }
                return
            }
        }
        if word & 0x1f80_0000 == 0x1280_0000 {  // MOVN, MOVZ, MOVK
            if word >> 29 & 3 == 3 { escape(read(rd), &state) }
            let shift = UInt64(word >> 21 & 3) * 16
            let immediate = UInt64(word >> 5 & 0xffff) << shift
            let mask: UInt64 = wide ? .max : 0xffff_ffff
            switch word >> 29 & 3 {
            case 0: write(.constant(~immediate & mask))
            case 2: write(.constant(immediate))
            case 3:
                if case .constant(let held) = read(rd) {
                    write(.constant((held & ~(0xffff << shift) | immediate) & mask))
                } else {
                    write(nil)
                }
            default: write(nil)
            }
            return
        }
        if word & 0x1f00_0000 == 0x1000_0000 {  // ADR, ADRP
            let immediate = UInt64((word >> 5 & 0x7ffff) << 2 | (word >> 29 & 3))
            let signed = immediate >= 1 << 20 ? immediate &- 1 << 21 : immediate
            return write(.constant(wide ? (address & ~0xfff) &+ signed &<< 12 : address &+ signed))
        }
        if word & 0x1f80_0000 == 0x1100_0000 {  // ADD, SUB with an immediate
            let immediate = UInt64(word >> 10 & 0xfff) << (word >> 22 & 1 == 1 ? 12 : 0)
            let subtract = word >> 30 & 1 == 1, flags = word >> 29 & 1 == 1
            var result: Value?
            if wide {
                switch held(rn) {
                case .address(let address):
                    result = .address(address.moved(subtract ? -Int64(immediate) : Int64(immediate)))
                case .constant(let number) where !subtract: result = .constant(number &+ immediate)
                default: break
                }
            } else if !(rd == 31 && flags) {
                escape(held(rn), &state)
            }
            if rd != 31 { state.registers[rd] = result } else if !flags { state.stack = result }
            return
        }
        if word & 0x7fe0_ffe0 == 0x2a00_03e0 {  // MOV
            if !wide && rd != 31 { escape(read(rm), &state) }
            return write(wide ? read(rm) : nil)
        }
        if word & 0xffe0_fc00 == 0x8b00_0000 {  // ADD of two registers
            var sum: Value?
            for (first, second) in [(read(rn), read(rm)), (read(rm), read(rn))] {
                guard case .address(let held) = first, case .offset(let offset) = second else { continue }
                sum = .address(held.adding(offset))
                if let call = state.calls[offset.metadata], proofs[call]?.elements != nil, offset.at >= 0x30,
                   (offset.at - 0x20) % 16 == 0 {
                    if let known = state.bases[held], known.metadata != offset.metadata {
                        state.spent.insert(held)
                    }
                    // What already stands at the base was written there as element 0.
                    if state.bases[held] == nil && state.live[held] != nil { state.written.insert(held) }
                    state.setBase(held, Base(metadata: offset.metadata, call: call))
                }
            }
            if sum == nil && rd != 31 {
                escape(read(rn), &state)
                escape(read(rm), &state)
            }
            return write(sum)
        }
        if Self.makesBuffer(word) {  // SUB, SUBS of two registers
            let extended = word >> 21 & 1 == 1
            let source = extended ? held(rn) : read(rn)
            let flags = word >> 29 & 1 == 1
            var result: Value?
            if case .address(let held) = source, held.region != .result, rd != 31 || extended && !flags {
                let region = Region.dynamic(address)
                regions.insert(address)
                if regions.count > 1024 { throw Declined(reason: "flowLimit") }
                try resolver.work.add(values: 1 + state.live.count + state.cells.count + state.written.count)
                let before = pathFlow ? Set(state.live.values.map(\.place)) : []
                for place in state.live.keys where place.region == region { state.live[place] = nil }
                state.cells = state.cells.filter { $0.key.region != region }
                state.bases = state.bases.filter { $0.key.region != region }
                state.baseOrder.removeAll { $0.region == region }
                state.spent = state.spent.filter { $0.region != region }
                state.written = state.written.filter { $0.region != region }
                result = .address(Address(region: region, constant: 0))
                state.unsafe.remove(region)
                if pathFlow { vanished(&state, before) }
            } else if !(rd == 31 && flags) {
                escape(source, &state)
                escape(read(rm), &state)
            }
            if rd != 31 { state.registers[rd] = result } else if extended && !flags { state.stack = result }
            return
        }
        if Self.isAccess(word) {
            return try memory(instruction, at: address, &state, &resolver)
        }
        guard let effect = instruction.effect, !Self.isUnmodelledAccess(word) else {
            return unmodelled(instruction, &state)
        }
        for register in Self.sources(word) { escape(read(register), &state) }
        for register in 0..<31 where effect.writes >> register & 1 != 0 { state.registers[register] = nil }
        if effect.writesSP { state.stack = nil }
    }

    /// SUB and SUBS Xd, Xn, Xm without a shift, and Xd, SP, Xm with any, the only form that takes SP.
    private static func makesBuffer(_ word: UInt32) -> Bool {
        word & 0xdfe0_fc00 == 0xcb00_0000
            || word & 0xdfe0_e3e0 == 0xcb20_63e0 && word >> 10 & 7 <= 4
    }

    /// Exclusives, acquire and release forms, atomics, vector structure loads and stores and DC ZVA are not
    /// modelled, whatever the table of effects knows of them. The other forms that are not fail `access`.
    static func isUnmodelledAccess(_ word: UInt32) -> Bool {
        word & 0x3f00_0000 == 0x0800_0000 || word & 0xbe00_0000 == 0x0c00_0000 || word & 0x3b00_0000 == 0x1900_0000
            || word & 0xffff_ffe0 == 0xd50b_7420
    }

    /// PRFM in its four forms, which is a hint.
    static func isPrefetch(_ word: UInt32) -> Bool {
        word & 0xffc0_0000 == 0xf980_0000 || word & 0xffe0_0c00 == 0xf880_0000 || word & 0xffe0_0c00 == 0xf8a0_0800
            || word & 0xff00_0000 == 0xd800_0000
    }

    /// A word that is not modelled counts as reading every register, sp included, and forgets x0 to x30, and sp
    /// when it writes sp back.
    mutating func unmodelled(_ instruction: SDBody.Instruction, _ state: inout State) {
        let word = instruction.word
        escape(state.stack, &state)
        for register in 0..<31 {
            escape(state.registers[register], &state)
            state.registers[register] = nil
        }
        // Writeback through sp: a vector structure, a pair, a pre- or post-indexed register, a tag store.
        let writesBack = word & 0xbe80_0000 == 0x0c80_0000 || word & 0x3a80_0000 == 0x2880_0000
            || word & 0x3b00_0400 == 0x3800_0400 || word & 0xff00_0400 == 0xd900_0400
        if instruction.effect?.writesSP == true || writesBack && word >> 5 & 31 == 31 { state.stack = nil }
    }

    /// The general registers that a word takes as operands, for the words that no case above models. A word that
    /// writes only flags, and a branch, takes none.
    static func sources(_ word: UInt32) -> [Int] {
        let rd = Int(word & 31), rn = Int(word >> 5 & 31), rm = Int(word >> 16 & 31), ra = Int(word >> 10 & 31)
        if word & 0x1f80_0000 == 0x1200_0000 { return word >> 29 & 3 == 3 && rd == 31 ? [] : [rn] }  // logical
        if word & 0x1f80_0000 == 0x1300_0000 { return word >> 29 & 3 == 1 ? [rn, rd] : [rn] }  // bit fields
        if word & 0x1f80_0000 == 0x1380_0000 { return [rn, rm] }  // EXTR
        if word & 0x0e00_0000 == 0x0a00_0000 {  // two or three registers
            if word & 0x1f00_0000 == 0x1b00_0000 { return [rn, rm, ra] }
            if word & 0x1fe0_0000 == 0x1a40_0000 { return [] }  // CCMP, CCMN
            if word & 0x5fe0_0000 == 0x5ac0_0000 { return [rn] }  // one source
            let flags = word & 0x1f00_0000 == 0x0b00_0000 ? word >> 29 & 1 == 1 : word >> 29 & 3 == 3
            return rd == 31 && flags ? [] : [rn, rm]
        }
        // From a general register into a vector one, and into a system register.
        if word & 0x5f20_fc00 == 0x1e20_0000 && [2, 3, 7].contains(word >> 16 & 7) { return [rn] }
        if word & 0x5f20_0000 == 0x1e00_0000 && [2, 3].contains(word >> 16 & 7) { return [rn] }
        if word & 0xbfe0_fc00 == 0x0e00_0c00 || word & 0xffe0_fc00 == 0x4e00_1c00 { return [rn] }
        if word & 0xfff0_0000 == 0xd510_0000 { return [rd] }
        return []
    }

    struct Access {
        var width: Int64 = 0, offset: Int64 = 0, writeback: Int64?, registers: [Int] = []
        var load = false, extends = false, indexed = false, modelled = true, vector = false
    }

    /// The form of a word that loads or stores one register or a pair.
    static func access(_ word: UInt32) -> Access {
        let rt = Int(word & 31), second = Int(word >> 10 & 31)
        let pair = word & 0x3a00_0000 == 0x2800_0000
        var found = Access(registers: [rt], vector: word >> 26 & 1 == 1)
        if pair {
            let operation = word >> 30, mode = word >> 23 & 3
            // Operation 1 is LDPSW when it loads; the store of that form tags memory.
            found.modelled = mode != 0 && operation != 3 && (found.vector || operation != 1 || word >> 22 & 1 == 1)
            found.width = found.vector ? 4 << Int64(operation) : (operation == 2 ? 8 : 4)
            found.extends = !found.vector && operation == 1
            let immediate = signed(word >> 15, 7) * found.width
            found.offset = mode == 1 ? 0 : immediate
            if mode != 2 { found.writeback = immediate }
            found.load = word >> 22 & 1 == 1
            found.registers = [rt, second]
        } else {
            let size = word >> 30, operation = word >> 22 & 3
            found.width = 1 << Int64(size)
            if found.vector {
                if operation >= 2 { found.modelled = size == 0; found.width = 16 }
                found.load = operation & 1 == 1
            } else {
                found.modelled = !(size == 3 && operation >= 2) && !(size == 2 && operation == 3)
                found.load = operation != 0
                found.extends = operation >= 2
            }
            if word >> 24 & 1 == 1 {
                found.offset = Int64(word >> 10 & 0xfff) * found.width
            } else {
                let mode = word >> 10 & 3, immediate = signed(word >> 12, 9)
                if word >> 21 & 1 == 1 {
                    found.indexed = true
                    found.modelled = found.modelled && mode == 2
                } else {
                    found.modelled = found.modelled && mode != 2
                    found.offset = mode == 1 ? 0 : immediate
                    if mode == 1 || mode == 3 { found.writeback = immediate }
                }
            }
        }
        return found
    }

    static func isAccess(_ word: UInt32) -> Bool {
        word & 0x3a00_0000 == 0x3800_0000 || word & 0x3a00_0000 == 0x2800_0000
    }

    /// The stores of x19 to x30 through `sp` in a body read through whose registers are all loaded from where they
    /// were put before the run ends.
    static func saves(_ body: SDBody) -> Set<Int> {
        Set(body.instructions.indices.filter { position in
            guard let effect = body.instructions[position].effect, effect.kind == .store, !effect.vector,
                  effect.width == 8, effect.rn == 31 else { return false }
            let stored = registers(effect)
            return !stored.isEmpty && stored.allSatisfy { (19...30).contains($0) }
                && loadedBack(body, position, effect)
        })
    }

    private static func registers(_ effect: ARM64Effect) -> [UInt8] {
        [effect.firstRegister, effect.secondRegister].prefix(Int(effect.registerCount)).map { $0 }
    }

    /// Is every register of the store at `position` loaded from where it was put, before the run ends, with nothing
    /// stored there in between and `sp` moved only in ways that are followed?
    private static func loadedBack(_ body: SDBody, _ position: Int, _ store: ARM64Effect) -> Bool {
        guard let offset = store.offset, let step = store.step else { return false }
        var pending: [Int64: UInt8] = [:]  // from the `sp` before the store
        for (index, register) in registers(store).enumerated() {
            pending[Int64(offset) + 8 * Int64(index)] = register
        }
        var moved = Int64(step)  // `sp` now, from the `sp` before the store
        for instruction in body.instructions.dropFirst(position + 1) {
            let effect = instruction.effect
            if effect?.kind == .return || effect?.kind == .branch { break }
            let access = effect.map { [.load, .store, .update].contains($0.kind) } ?? false
            guard let effect, !access || SwiftViewTreeReceives.modelledAccess(instruction.word) else {
                let word = instruction.word
                if word & 0xffff_f01f != 0xd503_201f && word >> 16 != 0xdac1 { return false }
                continue
            }
            if access && effect.rn == 31 {
                guard let offset = effect.offset, let step = effect.step else { return false }
                let start = moved &+ Int64(offset)
                if effect.kind == .load {
                    for (index, register) in registers(effect).enumerated() where effect.width == 8 && !effect.vector {
                        if pending[start &+ 8 * Int64(index)] == register { pending[start &+ 8 * Int64(index)] = nil }
                    }
                } else {
                    let size = effect.kind == .store ? Int64(effect.registerCount) * Int64(effect.width)
                                                     : max(Int64(effect.size), 1)
                    if pending.keys.contains(where: { start < $0 &+ 8 && $0 < start &+ size }) { return false }
                }
                moved = moved &+ Int64(step)
            } else if effect.writesSP {
                guard effect.kind == .add, effect.rd == 31, effect.rn == 31, let value = effect.value else {
                    return false
                }
                moved = moved &+ Int64(bitPattern: value)
            }
        }
        return pending.isEmpty
    }

    /// A load of `size` bytes from an address or a lost one takes an address out of a cell and gives a register that
    /// does not hold it: a vector register, one of another width, or only a part of the cell.
    mutating func readUnseen(_ value: Value?, _ size: Int64, followed: Bool, _ state: inout State) {
        for address in Self.named(value) {
            for (cell, held) in state.cells where cell.region == address.region {
                if address.constant == .min {
                    if !followed { escape(held, &state) }
                } else if cell.offsets == address.offsets, cell.constant < address.constant &+ size,
                          address.constant < cell.constant &+ 8,
                          !followed || (cell.constant &- address.constant) % 8 != 0 {
                    escape(held, &state)
                }
            }
        }
    }

    /// Loads and stores of one register or a pair; any other form is not modelled.
    mutating func memory(_ instruction: SDBody.Instruction, at site: UInt64, _ state: inout State,
                                 _ resolver: inout SMResolver) throws {
        let word = instruction.word
        let rn = Int(word >> 5 & 31)
        let form = Self.access(word)
        let (width, offset, writeback, registers) = (form.width, form.offset, form.writeback, form.registers)
        let (load, extends, modelled, vector) = (form.load, form.extends, form.modelled, form.vector)
        var indexed = form.indexed
        var base = rn == 31 ? state.stack : state.registers[rn]
        var somewhere = base  // where a load looks when its address is lost
        guard modelled else { return unmodelled(instruction, &state) }
        if indexed {
            let rm = Int(word >> 16 & 31)
            let other = rm == 31 ? nil : state.registers[rm]
            somewhere = Self.moved(Self.lost([base, other]), nil)
            var named: Address?
            // [Xn, Xm] with no shift or extension names the address that ADD Xd, Xn, Xm would give.
            if word >> 13 & 7 == 3 && word >> 12 & 1 == 0 {
                for (first, second) in [(base, other), (other, base)] {
                    if case .address(let held) = first, case .offset(let added) = second { named = held.adding(added) }
                }
            }
            if let named {
                base = .address(named)
                indexed = false
            } else if !load {
                escape(base, &state)
                escape(other, &state)
            }
        }
        if load {
            var read = Self.moved(somewhere, offset)
            if case .address(let address) = base, !indexed { read = .address(address.moved(offset)) }
            readUnseen(read, Int64(registers.count) * width, followed: width == 8 && !vector, &state)
        }
        // What is stored is taken before the base is written back.
        let held: [Value?] = registers.map { vector || $0 == 31 ? nil : state.registers[$0] }
        for (position, register) in registers.enumerated() {
            let at = offset + Int64(position) * width
            if load {
                var value: Value?
                switch base {
                case .address(let address) where !indexed && width == 8 && !vector:
                    let cell = address.moved(at)
                    // In an unsafe region a store that nobody saw may have changed it.
                    value = state.unsafe.contains(cell.region) ? Self.lost([state.cells[cell]]) : state.cells[cell]
                case .metadata(let key) where !indexed && !vector:
                    if at == -8 && width == 8 { value = .table(key) }
                    if at > 0 && width == 4 {
                        let loaded = Loaded(metadata: key, at: at)
                        value = .offset(loaded)
                        loads[loaded] = min(loads[loaded] ?? site, site)
                    }
                case .table(let key) where !indexed && !vector && width == 8:
                    value = .witness(key, at)
                case .constant(let held) where !indexed && !vector && width == 8:
                    value = try importedSlot(held &+ UInt64(bitPattern: at), &resolver).map { Value.imported(SMBytes($0)) }
                default:
                    if width == 8 && !vector { value = self.held(through: somewhere, at, state) }
                }
                if extends && !(width == 4 && { if case .offset = value { return true }; return false }()) {
                    value = nil
                }
                if !vector && register != 31 { state.registers[register] = value }
            } else if case .address(let address) = base, !indexed {
                let destination = address.moved(at)
                // Another store to a saved place loses what stands there.
                for one in saved where destination.overlaps(width, one.place) { outlive(one.value, &state) }
                saved.removeAll { destination.overlaps(width, $0.place) }
                try write(destination, width, &state, &resolver)
                if let value = held[position], width == 8 {
                    state.cells[destination] = value
                    if saving {
                        saved += Self.named(value).map { (destination, $0) }
                    } else if destination.region != .frame {
                        escape(value, &state)
                    }
                }
            } else {
                // Through a base or an index that is not known.
                escape(held[position], &state)
            }
        }
        if !load && !indexed { storeSomewhere(base, &state) }
        if let writeback, rn == 31 || !load || !registers.contains(rn) {
            var next: Value?
            if case .address(let address) = base { next = .address(address.moved(writeback)) }
            if case .lost = base { next = Self.moved(base, writeback) }
            if rn == 31 { state.stack = next } else { state.registers[rn] = next }
        }
    }

    // MARK: What a row states

    func outcome(_ place: UInt64) -> Outcome {
        if let found = slot(of: points[place] ?? [], conditional: false) { return found }
        if let first = exits.first?.value, first.place == place,
           exits.allSatisfy({ $0.value?.place == place && $0.value?.path == first.path }) {
            let value: [String: SMJSON] = [
                "function": .string(Self.hex(function)), "path": .array(first.path.map { .string($0) }),
            ]
            return .result(.object(value), ["slot:" + Self.hex(first.moved)])
        }
        let noted = reasons[place] ?? []
        return .unknown(["resultNotFollowed", "usedByCall", "writtenOver", "unlikeOnPaths"]
            .first { noted.contains($0) } ?? "notATupleElement")
    }

    /// `slot` and its evidence from the consumptions of one place; nil when there are none.
    func slot(of points: [Point], conditional: Bool) -> Outcome? {
        let found = points.sorted { ($0.at, $0.moved, $0.base.call) < ($1.at, $1.moved, $1.base.call) }
        guard let first = found.first else { return nil }
        guard found.allSatisfy({
            $0.base.metadata == first.base.metadata && $0.element == first.element && $0.path == first.path
        }) else { return .unknown("severalElements") }
        let given = proofs[first.base.call]
        var tuple: [String: SMJSON] = [
            "proof": .string(given?.proof ?? "call"), "metadata": .string(Self.hex(first.base.call)),
        ]
        var slot: [String: SMJSON] = [
            "function": .string(Self.hex(function)), "element": .integer(UInt64(first.element)),
            "instance": .array(Set(found.map(\.at)).sorted().map { .string(Self.hex($0)) }),
            "path": .array(first.path.map { .string($0) }),
        ]
        if let names = given?.elements, names.indices.contains(first.element) {
            tuple["type"] = .string("(" + names.joined(separator: ", ") + ")")
            slot["elementType"] = .string(names[first.element])
        }
        slot["tuple"] = .object(tuple)
        if conditional { slot["conditional"] = .bool(true) }
        var evidence = ["slot:" + Self.hex(first.moved)]
        if first.element > 0,
           let load = loads[Loaded(metadata: first.base.metadata, at: 0x20 + 16 * Int64(first.element))] {
            evidence.append("offset:" + Self.hex(load))
        }
        return .slot(.object(slot), evidence)
    }

    static func hex(_ value: UInt64) -> String { "0x" + String(value, radix: 16) }
}
