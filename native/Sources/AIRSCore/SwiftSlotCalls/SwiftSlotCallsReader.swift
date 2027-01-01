import Foundation

/// Reads the calls through dispatch tables of a Swift image. It runs the metadata, function map and slot
/// readers first, then the static data reader for the jump tables, then the flow over every function.
public struct SwiftSlotCallsReader: Sendable {
    public init() {}

    /// One thin Mach-O image: exactly the bytes of the selected slice. Throws `SwiftMetadataRefusal`.
    /// `progress` says where the read stands, and `part` hands out each document that is finished on the way.
    public func read(_ image: [UInt8], progress: ((SwiftReadProgress) -> Void)? = nil,
                     part: ((SwiftReadPart) -> Void)? = nil) throws -> SwiftSlotCalls {
        var building = try readyBuilding(image, progress: progress, part: part)
        return try building.document()
    }

    /// What reading the functions starts from.
    func readyBuilding(_ image: [UInt8], progress: ((SwiftReadProgress) -> Void)?,
                  part: ((SwiftReadPart) -> Void)?) throws -> SCBuilding {
        progress?(.init(step: "function tables", done: 0))
        let parts = try SwiftFunctionMapReader().readResolving(image)
        if let part {
            // With opcode pointers the pointers read here differ from those of the single reader, whose
            // documents are the ones handed out.
            if parts.resolver.image.fixups.isEmpty {
                let single = try SwiftFunctionMapReader().readWithMetadata(image)
                part(.functions(single.functions, single.metadata))
            } else {
                part(.functions(parts.functions, parts.metadata))
            }
        }
        progress?(.init(step: "dispatch slots", done: 0))
        var tables = SSBuilding(resolver: parts.resolver, metadata: parts.metadata, functions: parts.functions)
        let slots = try tables.document()
        // D's document with D's own instruction table decides which jumps go through a table (§3).
        // D reads F by itself, with its own pointers, which differ from those here where there are opcodes.
        progress?(.init(step: "static data", done: 0))
        let data = try SwiftStaticDataReader().readWithBranches(
            image, functions: parts.resolver.image.fixups.isEmpty ? nil : parts.functions)
        part?(.staticData(data.document))
        var building = SCBuilding(resolver: tables.resolver, metadata: parts.metadata, functions: parts.functions,
                                  slots: slots)
        try building.findTableJumps(data.document)
        building.branches = data.branches
        building.records = data.document.records.map(\.address)
        building.captureDescriptors = Set(data.document.records.filter {
            $0.state == "proven" && $0.kind == "captureDescriptor"
        }.map(\.address))
        building.progress = progress
        return building
    }
}

/// Why a function has a receiver, and of which class.
struct SCReceiver {
    let type: UInt64
    let instance: Bool
}

/// A value witness (§5.1): the register of its own metadata, and the type when its tables name one.
struct SCWitness {
    let register: Int
    let type: UInt64?
}

/// The generic arguments in the metadata of a generic struct or enum: the parameters first.
struct SCArguments {
    let parameters: Int
    let witnesses: Int
}

/// The tables of S by what the rows ask of them.
struct SCTables {
    var all: [SwiftDispatchSlots.Table] = []
    var slots: [String: [SwiftDispatchSlots.Slot]] = [:]
    /// The positions of the tables of the kinds `class` and `runtimeClass` of each class.
    var ofClass: [UInt64: [Int]] = [:]
    /// Each class and those whose chain holds it.
    var family: [UInt64: Set<UInt64>] = [:]
    var valueWitness: [UInt64: Int] = [:]
    var protocolWitness: [UInt64: [Int]] = [:]

    static func key(_ table: SwiftDispatchSlots.Table) -> String {
        "\(table.kind) \(table.address) \(table.conformance ?? 0)"
    }

    /// The slots of one table; those of two tables at one address are both here.
    func rows(_ table: SwiftDispatchSlots.Table) -> [SwiftDispatchSlots.Slot] {
        slots["\(table.kind) \(table.address)"] ?? []
    }
}

/// What every reading of the functions starts from.
struct SCGround {
    let program: SDProgram
    let end: UInt64
    let data: [(start: UInt64, end: UInt64)]
    let asyncPointers: [UInt64: UInt64]
    let others: Set<Int>
    let stubSymbols: [UInt64: String]
}

/// What one reading of a function gave.
/// A `likely` and the position of its row.
typealias SCLikely = (row: Int, likely: SwiftLikely)

struct SCRead {
    var sites: [SCSite] = []
    var uses = SCUses()
    var calls: [SCCall] = []
    var tails = Set<UInt64>()
    var entered = false
    /// The `BR`s by which the function is entered: those that no rule takes, ascending.
    var rejected: [UInt64] = []
    var spared: [UInt64] = []
    var exits: [SCExit] = []
    /// Whether the function can give no function value: it has a `BR` form or can run past its end.
    var opaque = false
}

struct SCBuilding {
    var resolver: SMResolver
    let metadata: SwiftMetadataDocument
    let functions: SwiftFunctionMap
    let slots: SwiftDispatchSlots
    var progress: ((SwiftReadProgress) -> Void)?
    var result: SwiftSlotCalls
    var tables = SCTables()
    var types: [UInt64: SwiftDispatchSlots.NominalType] = [:]
    var generic = Set<UInt64>()
    private var accessorOfType: [UInt64: UInt64] = [:]
    private(set) var exports: [UInt64: Int]?
    private var imports = Set<[UInt8]>()
    var hierarchyKnown = true
    var receivers: [UInt64: SCReceiver] = [:]
    var valueWitnesses: [UInt64: SCWitness] = [:]
    var arguments: [UInt64: SCArguments] = [:]
    var captureDescriptors = Set<UInt64>()
    var metadataImports = SCMetadataImports()
    /// Each box destroyer with the offsets in its object of the metadata words of every record that names it.
    var destroyers: [UInt64: Set<Int64>] = [:]
    /// Each method with a receiver object with the offsets in its class metadata that hold generic arguments.
    var selfArguments: [UInt64: Set<Int64>] = [:]
    var tableJumps: [UInt64: SCTableJump] = [:]
    /// The table branches of D and where D's records start, ascending.
    var branches: Set<SDCode.TableBranch> = []
    var records: [UInt64] = []
    /// What the plain `BR`s that can be open switches could lead to, and their anchors and tables.
    /// §3: what the last rows were made with: the functions with another entry, and of them those that a constant
    /// target through a register enters behind their start.
    private(set) var enteredFunctions = Set<Int>()
    private var middledFunctions = Set<Int>()
    /// §8.1, `contextKeepsTables`: the uses of the address of the start of an async part.
    private(set) var partWords: [SCPartWord] = []
    var possible: [UInt64: (key: SCCaseKey, cases: Set<UInt64>)] = [:]
    /// The functions that are internal but for the other entries of their callers, with those callers.
    private var callers: [UInt64: Set<Int>] = [:]
    var passed: [SCArgument: SCPassed] = [:]
    /// §5.4: what the functions give back in x0 and x1, the internal functions, and why others are not.
    var returnedValues: [SCResult: SCPassed] = [:]
    var internalStarts = Set<UInt64>()
    /// §5.2: the functions that fail condition 6 alone: nothing leads into them.
    var unledStarts = Set<UInt64>()
    var notInternal: [UInt64: Int] = [:]
    /// §5.4, kept memory: the functions that keep an async context (clause 1), and those that can be the rest of
    /// a coroutine (clause 3).
    var contextKeepers = Set<UInt64>()
    var coroutineRests = Set<UInt64>()
    /// The functions whose address a code word gives, or that of a record of them (§5.2, condition 1).
    private(set) var codeGiven = Set<UInt64>()
    /// The functions that D gives for each of its async function pointer records.
    var staticRecords: [UInt64: Set<UInt64>] = [:]
    /// The starts of functions that are no stub and no data word, and for each the leaf test of §5.4.
    var functionAddresses = Set<UInt64>()
    /// The functions that take no context (§5.4).
    var contextFree = Set<UInt64>()
    /// Whether the `BLR` form at an address is a transparent call, kept so that each row is built once for it.
    var transparentSites: [UInt64: Bool] = [:]
    /// The functions that take a context (§5.4).
    var contextTaking = Set<UInt64>()
    /// The calls of each internal function, for the detail of an open row.
    var passingCalls: [UInt64: [(caller: UInt64, call: SCCall)]] = [:]
    /// Every address that a pointer slot, a use, an ADR or an ADRP and ADD states, ascending.
    private var stated: [SCStated] = []
    /// The pointer slots, ascending, and what signed words outside the code lead to in the functions, once asked.
    var sortedSlots: [UInt64] = []
    var wordTargets: [UInt64]?
    /// §5.2: the words of proven records, which count from their own address alone.
    var ownWords = Set<UInt64>()
    /// What the refusals of the function that was asked last share.
    var refused = SCRefusalContext()
    /// Where a function fails condition 1 and 3 of §5.2, and every direct branch to each target.
    var waysIn: [UInt64: UInt64] = [:]
    var failingWords: [UInt64: UInt64] = [:]
    var branchesTo: [UInt64: [(at: UInt64, holder: Int?)]] = [:]
    /// §3: the registers that can hold a frame address before each word of the function that was asked last.
    var bases: (function: UInt64, masks: [UInt32])?
    /// False when some pointer slots cannot be listed, so that no function is closed inside, and none has
    /// a receiver or is a value witness.
    private(set) var entriesReadable = false

    var image: SMImage { resolver.image }

    init(resolver: SMResolver, metadata: SwiftMetadataDocument, functions: SwiftFunctionMap,
         slots: SwiftDispatchSlots) {
        self.resolver = resolver
        self.metadata = metadata
        self.functions = functions
        self.slots = slots
        result = SwiftSlotCalls(image: metadata.image)
    }

    mutating func findTableJumps(_ data: SwiftStaticData) throws {
        var cases: [UInt64: Set<UInt64>] = [:]
        for reference in data.references where reference.role == "case" {
            try resolver.work.add(values: 1)
            if let target = reference.address { cases[reference.record, default: []].insert(target) }
        }
        var found: [UInt64: SCTableJump] = [:]
        var twice = Set<UInt64>()
        for record in data.records where record.state == "proven" && record.kind == "jumpTable" {
            let targets = (cases[record.address] ?? []).sorted()
            try resolver.work.add(values: 1 + targets.count)
            let jump = SCTableJump(table: record.address, targets: targets,
                                   text: targets.map { "0x" + String($0, radix: 16) })
            for branch in record.provenBy {
                try resolver.work.add(values: 1)
                if found.updateValue(jump, forKey: branch) != nil { twice.insert(branch) }
            }
        }
        // A branch that two records name has no one table.
        for branch in twice { found[branch] = nil }
        tableJumps = found
        // §3, direct async calls: the records that D proves.
        let pointers = Set(data.records.filter { $0.state == "proven" && $0.kind == "asyncFunctionPointer" }
            .map(\.address))
        for reference in data.references where reference.role == "function" && pointers.contains(reference.record) {
            try resolver.work.add(values: 1)
            if let f = reference.address { staticRecords[reference.record, default: []].insert(f) }
        }
    }

    /// §3: the possible cases of each plain `BR` that D's flow reads a table for and that no record makes a
    /// table jump.
    private mutating func findPossibleCases(_ program: SDProgram, end: UInt64,
                                            data: [(start: UInt64, end: UInt64)]) throws {
        if branches.isEmpty { return }
        let places = try SDPlaces(image, &resolver.work)
        try resolver.work.add(values: branches.count)
        // A `BR` of several tables is no open switch.
        var tablesOfBranch: [UInt64: Int] = [:]
        for branch in branches { tablesOfBranch[branch.branch, default: 0] += 1 }
        for branch in branches.sorted(by: { ($0.branch, $0.table) < ($1.branch, $1.table) }) {
            let table = branch.table, width = UInt64(branch.width)
            guard tableJumps[branch.branch] == nil, tablesOfBranch[branch.branch] == 1, width > 0, table % width == 0,
                  let place = places.holding(table), place.inText, branch.functionEnd > branch.function else { continue }
            var low = 0, high = records.count
            while low < high {
                let middle = (low + high) / 2
                if records[middle] <= table { low = middle + 1 } else { high = middle }
            }
            let limit = min(low < records.count ? records[low] : place.end, place.end)
            // More than 4096 possible entries make no open switch.
            guard limit > table, (limit - table) / width <= 4096 else { continue }
            let count = Int((limit - table) / width)
            guard count > 0, image.isMapped(table, count * branch.width),
                  let start = try? image.offset(table, count * branch.width) else { continue }
            var cases = Set<UInt64>()
            for index in 0..<count {
                try resolver.work.add(1)
                var value: UInt64 = 0
                for byte in 0..<branch.width {
                    value |= UInt64(image.bytes[start + index * branch.width + byte]) << UInt64(8 * byte)
                }
                if branch.signed {
                    let spare = UInt64(64 - 8 * branch.width)
                    value = UInt64(bitPattern: Int64(bitPattern: value << spare) >> Int64(spare))
                }
                let target = branch.anchor &+ value << UInt64(branch.shift)
                if target % 4 == 0, target >= branch.function, target < branch.functionEnd,
                   !SCImage.isData(target, data) {
                    cases.insert(target)
                } else if index == 0 {
                    break
                }
            }
            if cases.isEmpty { continue }
            let key = SCCaseKey.open(table: table, anchor: branch.anchor, width: branch.width,
                                     shift: Int(branch.shift), signed: branch.signed)
            possible[branch.branch] = (key, cases)
        }
    }

    /// What the readings of the functions start from, made before the first of them: in a method of its own, so
    /// that what it needs on the stack is free again when they run. A thread that reads can have a small stack.
    mutating func prepare() throws
        -> (ground: SCGround, flow: SCFlow, pointers: [(slot: UInt64, target: UInt64)]) {
        try index()
        var symbols: [UInt64: String] = [:]
        var pointers: [(slot: UInt64, target: UInt64)] = []
        let pointerSlots = try resolver.pointers.slots(&resolver.work)
        try resolver.work.add(values: pointerSlots.count)
        sortedSlots = pointerSlots.sorted()
        for slot in pointerSlots {
            try resolver.work.add(values: 1)
            do {
                switch try resolver.resolve(slot) {
                case .symbol(let name): symbols[slot] = name; imports.insert(Array(name.utf8))
                case .local(let target): pointers.append((slot, target))
                }
            } catch is SMDeclined {}
        }
        exports = try SCImage.exports(image, &resolver.work)
        hierarchyKnown = isHierarchyKnown()
        // The slots above are those that D reads: in an image without chained fixups those of its opcodes.
        entriesReadable = image.fixups.isEmpty ? resolver.pointers.declined == nil
            : try SCImage.chainsReadable(image, resolver.pointers, &resolver.work)
        // No symbol is fixed when the pointers are not all read.
        if entriesReadable { metadataImports = try SCMetadataImports(image, symbols, &resolver.work) }

        var reader = try SDCodeReader(&resolver)
        reader.symbols = symbols
        reader.literalUses = false
        let program = reader.program()
        let end = reader.functionsEnd
        let data = try SCImage.data(image, &resolver.work)
        // The facts of the static data contract, with the larger table. Pointer slots are not given: a slot that
        // leads into a function would make the flow drop the uses that state addresses here.
        let code = try reader.read(&resolver)
        partWords = try usesOfParts(code.uses)
        ownWords = try provenWords(pointers, symbols, pointerSlots)
        try findPossibleCases(program, end: end, data: data)

        var accessors: [UInt64: SCType?] = [:]
        for type in functions.types {
            guard let accessor = type.accessor?.function else { continue }
            // Two descriptors with one accessor name no type.
            accessors[accessor] = accessors[accessor] == nil ? .some(.local(type.address)) : .some(nil)
        }
        var points: [UInt64: SCType] = [:]
        for type in slots.types { for point in type.metadata { points[point] = .local(type.address) } }
        for table in slots.tables where table.kind == "class" {
            if let type = table.type, type != table.address { points[table.address] = .local(type) }
        }
        let witnessRanges = tables.protocolWitness.keys.sorted().compactMap { address in
            tables.protocolWitness[address]!.compactMap { tables.all[$0].end }.min().map { (start: address, end: $0) }
        }
        var flow = SCFlow(program: program, accessors: accessors, stubs: reader.stubSymbols, metadata: points,
                          classes: Set(metadata.types.filter { $0.kind == "class" }.map(\.address)),
                          witnesses: witnessRanges, tableJumps: tableJumps,
                          possible: possible.mapValues { (key: $0.key, targets: $0.cases.sorted()) },
                          asynchronous: asynchronousFunctions(),
                          generics: genericAccessors(accessors),
                          helpers: try mangledNameHelpers(program, stubs: reader.stubSymbols),
                          arm64e: metadata.image.architecture == "arm64e")
        // The sums first: every rule of §5 takes a page only to the `ADD`s that it reaches (§3).
        let handled = try handledFunctions(program, end: end)
        let sums = try pageSums(program, handled, SCTakes(image, program, end, data), &flow)
        try findReceivers(program, end: end, data: data, uses: Array(code.uses), pointers: pointers,
                          pointerSlots: pointerSlots, summed: Set(sums.map(\.address)))
        flow.watched = Set(callers.keys)
        try state(sums, &flow)
        functionAddresses = Set(program.starts.indices.filter {
            reader.stubSymbols[program.starts[$0]] == nil
                && program.body($0).instructions.first?.isData != true
        }.map { program.starts[$0] })
        let asyncPointers = asynchronousRecords(program)

        let others = try otherEntries(program, end: end, handled: handled)
        return (SCGround(program: program, end: end, data: data, asyncPointers: asyncPointers, others: others,
                         stubSymbols: reader.stubSymbols), flow, pointers)
    }

    /// The sums of an `ADRP` and an `ADD` that its page reaches, by function (§3, *Where a page goes*). No word
    /// is left out here; *closed inside* leaves its words out where it reads them.
    private mutating func pageSums(_ program: SDProgram, _ handled: Set<Int>, _ walks: SCTakes,
                                   _ flow: inout SCFlow) throws -> [SCStated] {
        var walks = walks
        var found: [SCStated] = []
        let partsAt = Set(partStarts().joined())
        for index in program.starts.indices {
            let body = program.body(index)
            try resolver.work.add(body.instructions.count)
            var pages: [Int] = [], adds: [Int] = []
            for (position, instruction) in body.instructions.enumerated() where !instruction.isData {
                let word = instruction.word
                if word & 0x9f00_0000 == 0x1000_0000, let value = instruction.effect?.value, partsAt.contains(value) {
                    partWords.append(SCPartWord(address: value, from: body.address(position)))
                }
                if word & 0x9f00_0000 == 0x9000_0000, instruction.effect?.value != nil { pages.append(position) }
                if word & 0xffc0_0000 == 0x9100_0000 { adds.append(position) }
            }
            if pages.isEmpty || adds.isEmpty { continue }
            let cases = try flow.switches(body, &resolver)
            var sums: [UInt64: Set<UInt64>] = [:]
            for page in pages {
                var visited = 0
                let reached = try SCPages.reached(body, page, cases, handled: handled.contains(index), &visited) {
                    try walks.takes($0, $1, flow, &resolver)
                }
                try resolver.work.add(values: visited + (reached?.count ?? adds.count))
                let value = body.instructions[page].effect!.value!
                for add in reached.map(Array.init) ?? adds {
                    let sum = value &+ UInt64(body.instructions[add].word >> 10 & 0xfff)
                    sums[sum, default: []].insert(body.address(add))
                }
            }
            for (sum, words) in sums {
                found.append(SCStated(address: sum, words: words.sorted()))
                if partsAt.contains(sum) { partWords += words.map { SCPartWord(address: sum, from: $0) } }
            }
        }
        return found
    }

    /// Adds the sums to what is stated, and gives all of it to the flow.
    private mutating func state(_ sums: [SCStated], _ flow: inout SCFlow) throws {
        stated += sums
        try resolver.work.add(values: stated.count)
        stated.sort { $0.address < $1.address }
        flow.stated = stated
        flow.entriesReadable = entriesReadable
    }

    mutating func document() throws -> SwiftSlotCalls {
        let prepared = try prepare()
        let ground = prepared.ground, pointers = prepared.pointers
        let program = ground.program, end = ground.end, data = ground.data
        var flow = prepared.flow
        var reads: [SCRead] = []
        for index in program.starts.indices {
            progress?(.init(step: "functions", done: index + 1, total: program.starts.count))
            reads.append(try read(index, strict: false, ground, &flow))
        }
        var strict = Set<Int>()
        result.calls = try settle(&reads, &strict, ground, &flow, wanted: nil)
        try countOutside(program, end: end, data: data)
        finish()
        var strings = 0, items = 0
        result.json.measure(items: &items, strings: &strings)
        try SMBudget.require(items <= SMBudget.items && strings <= SMBudget.strings)
        let settled = flow
        let callee = try calleeLikely(reads, strict, ground, settled)
        let tail = try tailLikely(reads, ground, pointers, &flow)
        stateLikely([callee ?? [], tail])
        // §5.5, then the reading that contains that of `calleeKeepsFrame`, for the rows that both leave alone.
        try stateWays(reads, strict, ground, pointers, flow)
        // The readings that contain the first, each for the rows that those before it leave alone. Each gives
        // nothing when one that it contains met a limit. One call site keeps this frame small: the readings
        // run deep, and a thread that reads can have a small stack.
        var contained = callee
        for assumption in [SwiftLikely.spillAssumption, SwiftLikely.storeAssumption] {
            guard let given = contained, let found = try calleeLikely(reads, strict, ground, settled,
                                                                      assumption: assumption,
                                                                      without: Set(given.map(\.row))) else { break }
            stateLikely([found])
            contained = given + found
        }
        // §8.1: the last, which contains none and is contained in none.
        if let found = try contextLikely(reads, strict, ground, pointers, settled) { stateLikely([found]) }
        return result
    }

    /// What the functions give in one reading, for the rows. `strict` holds those where every call reads x8.
    mutating func read(_ index: Int, strict: Bool, _ ground: SCGround,
                               _ flow: inout SCFlow) throws -> SCRead {
        let program = ground.program, end = ground.end, data = ground.data, asyncPointers = ground.asyncPointers
            try Task.checkCancellation()
            var result = SCRead()
            result.sites = try flow.function(index, strict: strict, &resolver)
            result.uses = SCUses(used: flow.used, sized: flow.sized, graph: flow.graph)
            result.calls = flow.calls
            result.spared = flow.witnessSpared
            result.exits = flow.exits
            result.opaque = result.sites.contains { $0.isJump }
                || !(program.body(index).instructions.last.map {
                    !$0.isData && [.return, .branch, .trap].contains($0.effect?.kind)
                } ?? false)
            let start = program.starts[index]
            let next = index + 1 < program.starts.count ? program.starts[index + 1] : end
            var silent = Set<UInt64>()
            for site in result.sites where site.form == "br"
                && (tableJumps[site.address] != nil || flow.openSwitches.contains(site.address)) {
                try resolver.work.add(values: program.body(index).instructions.count)
                SCFormingWords.add(program.body(index), site.address, to: &silent)
            }
            /// The words that a call of the function leads to with x30 as it left it.
            var behind: [Bool]?
            for position in result.sites.indices where result.sites[position].isJump {
                let site = result.sites[position]
                if site.form == "br", tableJumps[site.address] != nil || flow.openSwitches.contains(site.address) {
                    continue
                }
                findAsync(&result.sites[position], asyncPointers, flow)
                if result.sites[position].asyncReturn || result.sites[position].direct != nil {
                    result.tails.insert(site.address)
                    continue
                }
                var leaves = false
                /// The address of the load that a loaded term is out of, and the others of a joined load.
                var taken: UInt64?
                var others: [UInt64] = []
                func take(_ set: Int32, _ at: UInt64) {
                    taken = at
                    others = Array(flow.terms.addresses(set, at).dropFirst())
                }
                switch flow.terms[site.target.term] {
                case .imported: leaves = true
                case .address(let address): leaves = address < start || address >= next
                case .load(_, let set, _, let at): take(set, at)
                case .code(let term): if case .load(_, let set, _, let at) = flow.terms[term] { take(set, at) }
                default: break
                }
                // A constant or imported target: the stack pointer and x30 have to be those of the start, else
                // the callee comes back behind a call of the function.
                if leaves {
                    let body = program.body(index)
                    if behind == nil { behind = try program.behindCalls(index, &resolver.work) }
                    leaves = site.stackAtStart && !(body.index(of: site.address).map { behind![$0] } ?? true)
                }
                if !leaves, site.stackAtStart, let load = taken ?? site.pointerLoad {
                    let body = program.body(index), graph = result.uses.graph
                    leaves = try ([load] + others).allSatisfy { try isUnframed($0, body, graph) }
                        && isClosedInside(index, start, next, silent, &flow)
                }
                // What neither case makes a tail call can be a witness jump, which only its row proves.
                if !leaves, isWitnessJump(site, flow) {
                    // The whole row, in which what callers pass proves nothing.
                    let held = passed
                    passed = [:]
                    defer { passed = held }
                    leaves = try row(site, start, open: false, result.uses, jump: true, &flow).convention != nil
                }
                // Nor any of these: a jump with a whole target.
                if !leaves {
                    leaves = try leavesWithWholeTarget(site, program.body(index), result.uses.graph, &flow)
                        && isClosedInside(index, start, next, silent, &flow)
                        && noWordLeadsInside(start, next, program, end, data)
                }
                if leaves {
                    result.tails.insert(site.address)
                } else {
                    result.entered = true
                    result.rejected.append(site.address)
                }
            }
            return result
    }

    /// §3: an async return and a direct async call come before the rows of §4.
    func findAsync(_ site: inout SCSite, _ asyncPointers: [UInt64: UInt64], _ flow: SCFlow) {
        switch flow.terms[site.target.term] {
        case .imported, .address: site.asyncReturn = false
        case .code(let term):
            if case .address(let record) = flow.terms[term], site.released,
               !metadata.image.architecture.hasPrefix("arm64e") || site.form == "br" {
                site.direct = asyncPointers[record]
            }
        default: break
        }
    }

    /// The rows from the readings of all functions: other entries, §5.2 to §5.4. With `wanted`, only those of
    /// these sites.
    mutating func settle(_ reads: inout [SCRead], _ strict: inout Set<Int>, _ ground: SCGround,
                                 _ flow: inout SCFlow, wanted: Set<UInt64>?) throws -> [SwiftSlotCalls.Call] {
        let program = ground.program, end = ground.end, data = ground.data
        // §3: each witness call by which an address did not lower `low` has to be one by its row. A function
        // where one is not is read again, and with it what callers pass.
        var entered = ground.others
        /// The functions that a constant target through a register enters behind their start.
        var middled = Set<Int>()
        while true {
            middled = []
            entered = ground.others.union(reads.indices.filter { reads[$0].entered })
            // §3: a call or jump through a register to an address behind the start of a function enters it there.
            for read in reads {
                try resolver.work.add(values: read.sites.count)
                for site in read.sites {
                    var term = site.target.term
                    if case .code(let of) = flow.terms[term] { term = of }
                    if case .address(let address) = flow.terms[term],
                       let other = Self.function(containing: address, program, end), program.starts[other] != address {
                        entered.insert(other)
                        middled.insert(other)
                    }
                }
            }
            // §5.2: a function is internal when no call of it is in a function with another entry, and something
            // leads in.
            let called = callers.filter { $0.value.isDisjoint(with: entered) }
            internalStarts = try ledInto(called, program.starts)
            unledStarts = Set(called.keys).subtracting(internalStarts)
            var calls: [(caller: UInt64, call: SCCall)] = []
            for index in reads.indices { calls += reads[index].calls.map { (program.starts[index], $0) } }
            let exits = reads.indices.map {
                (function: program.starts[$0], exits: reads[$0].exits,
                 opaque: reads[$0].opaque || entered.contains($0))
            }
            try solvePassed(calls, exits, flow)
            var again: [Int] = []
            for index in reads.indices where !reads[index].spared.isEmpty && !strict.contains(index) {
                let start = program.starts[index]
                for address in reads[index].spared {
                    var stated = false
                    if !entered.contains(index), let site = reads[index].sites.first(where: { $0.address == address }) {
                        stated = try row(site, start, open: false, reads[index].uses, &flow).convention != nil
                    }
                    if !stated { again.append(index); break }
                }
            }
            if again.isEmpty { break }
            for index in again {
                strict.insert(index)
                reads[index] = try read(index, strict: true, ground, &flow)
            }
        }
        findKeptMemory(program, flow)

        var items = 0
        var rows: [SwiftSlotCalls.Call] = []
        // §5.4: which functions take a context. A start that is an async return or continuation can hold an error
        // in x20.
        var errors = Set<UInt64>()
        for list in [functions.asyncReturns, functions.asyncContinuations] {
            errors.formUnion(list.compactMap(\.function.function))
        }
        let followed = functionAddresses.subtracting(errors)
        /// For each function, those whose ways go on to it by a `B`.
        var comes: [Int: [Int]] = [:]
        var takes: [Int] = []
        for index in program.starts.indices where followed.contains(program.starts[index]) {
            let ways = try contextWays(index, followed, program.body(index), reads[index].uses.graph,
                                       reads[index].sites, program, flow, stubs: ground.stubSymbols)
            if ways.use { takes.append(index) }
            for other in ways.goes { comes[other, default: []].append(index) }
        }
        while let index = takes.popLast() {
            guard contextTaking.insert(program.starts[index]).inserted else { continue }
            takes += comes[index] ?? []
        }
        // §5.4: which functions take no context. A function that leads to one that takes one takes one itself.
        var direct = Set<UInt64>(), callers: [UInt64: [UInt64]] = [:]
        for index in program.starts.indices {
            let start = program.starts[index]
            let needs = try contextNeeds(program.body(index), start, reads[index].sites, reads[index].uses,
                                         entered: entered.contains(index), &flow,
                                         stubs: ground.stubSymbols)
            if needs.read { direct.insert(start) }
            for target in needs.calls { callers[target, default: []].append(start) }
        }
        var taking = Array(direct)
        while let target = taking.popLast() {
            for caller in callers[target] ?? [] where direct.insert(caller).inserted { taking.append(caller) }
        }
        contextFree = functionAddresses.subtracting(direct)
        for index in program.starts.indices {
            let start = program.starts[index]
            var sites = reads[index].sites
            if let wanted, !sites.contains(where: { wanted.contains($0.address) }) { continue }
            // §5.4, after the fixed points: what a call through a witness leaves in x20 can hang on what is passed.
            if !entered.contains(index) {
                try findPairs(&sites, reads[index].tails, program.body(index), start, reads[index].uses, &flow,
                              program: program, stubs: ground.stubSymbols)
            }
            for site in sites {
                if let wanted, !wanted.contains(site.address) { continue }
                try resolver.work.add(values: 1)
                if entered.contains(index) {
                    var call = SwiftSlotCalls.Call(address: site.address, function: start, form: site.form)
                    call.reason = "otherEntry"
                    if flow.readsSigned { call.signed = SwiftSlotCalls.Signed(wordAlone: site.form) }
                    rows.append(call)
                } else {
                    var row = try call(site, start, sites, reads[index].tails, program.body(index),
                                       reads[index].uses, entered, program, &flow, stubs: ground.stubSymbols)
                    row.signed = site.signed.map { flow.signed($0) }
                    rows.append(row)
                }
                // Ends a document that is too large before its rows are all made.
                items += 1 + rows[rows.count - 1].loads.reduce(0) { $0 + 1 + $1.also.count }
                    + rows[rows.count - 1].targets.count
                    + rows[rows.count - 1].symbols.count
                try SMBudget.require(items <= SMBudget.items)
            }
        }
        enteredFunctions = entered
        middledFunctions = middled
        return rows
    }

    /// §8.1: beside each unknown row, what it states under `assumption`: that of the static data contract §7.1,
    /// `calleeKeepsSpills` or `storesKeepSpills`. Only the functions are read again that asked for a call or a
    /// store to which it matters, in copies of the reader and its flow. A limit met there gives nil. The rows at
    /// the positions of `without` are given none.
    private func calleeLikely(_ reads: [SCRead], _ strict: Set<Int>, _ ground: SCGround,
                              _ flow: SCFlow, assumption: String = SwiftLikely.assumption,
                              without skipped: Set<Int> = []) throws -> [SCLikely]? {
        let spills = assumption != SwiftLikely.assumption, stores = assumption == SwiftLikely.storeAssumption
        var asking = flow.program.asked.functions
        if spills { asking.formUnion(flow.spilled) }
        if stores { asking.formUnion(flow.stored) }
        if flow.program.asked.limited { return nil }
        if asking.isEmpty { return [] }
        // A row of an unread image or of another entry gets none.
        let without: Set<String> = ["pointersNotRead", "otherEntry"]
        let wanted = Set(result.calls.indices.filter {
            result.calls[$0].state == "unknown" && !without.contains(result.calls[$0].reason ?? "")
                && !skipped.contains($0)
        }.map { result.calls[$0].address })
        if wanted.isEmpty { return [] }
        let differing = asking.sorted()
        var other = self, again = flow, readings = reads, strictly = strict
        again.program.assuming = true
        again.program.asked = SDAsked()
        again.readsSigned = false
        again.keepsSpills = spills
        again.keepsStores = stores
        other.resolver.work = SMWork()
        other.passed = [:]
        other.returnedValues = [:]
        other.internalStarts = []
        other.passingCalls = [:]
        other.transparentSites = [:]
        other.contextTaking = []
        other.refused = SCRefusalContext()
        other.bases = nil
        let given: [SwiftSlotCalls.Call]
        do {
            for index in differing {
                strictly.remove(index)
                readings[index] = try other.read(index, strict: false, ground, &again)
            }
            given = try other.settle(&readings, &strictly, ground, &again, wanted: wanted)
        } catch is SwiftMetadataRefusal {
            return nil
        }
        var rows: [UInt64: SwiftSlotCalls.Call] = [:]
        for call in given where call.state != "unknown" { rows[call.address] = call }
        var found: [SCLikely] = []
        for position in result.calls.indices where wanted.contains(result.calls[position].address) {
            guard let row = rows[result.calls[position].address],
                  let more = SwiftLikely(beside: result.calls[position].json, row.json,
                                         apart: ["state", "reason", "refusal", "conventionReason"],
                                         assumption: assumption)
            else { continue }
            found.append((position, more))
        }
        return found
    }

    /// §8.1: beside each `otherEntry` row of a function whose `BR`s all stand after its frame was given back, what it
    /// states when they leave the function. A limit met there gives none of them.
    private mutating func tailLikely(_ reads: [SCRead], _ ground: SCGround,
                                     _ pointers: [(slot: UInt64, target: UInt64)],
                                     _ flow: inout SCFlow) throws -> [SCLikely] {
        // A pointer that is not read can lead to any word.
        if !entriesReadable { return [] }
        let program = ground.program
        // Each function is read by itself, with nothing that another gave under the assumption.
        var rowAt: [UInt64: Int] = [:]
        for (position, row) in result.calls.enumerated() where row.state == "unknown" && row.reason == "otherEntry" {
            rowAt[row.address] = position
        }
        var likely: [SCLikely] = []
        let work = resolver.work, transparent = transparentSites
        let jumps = tableJumps, open = possible, openSwitches = flow.openSwitches
        resolver.work = SMWork()
        do {
            // The functions that a pointer slot leads into behind their start: a `BR` can go there.
            var inside = Set<Int>()
            for pointer in pointers {
                try resolver.work.add(values: 1)
                if let index = Self.function(containing: pointer.target, program, ground.end),
                   program.starts[index] != pointer.target { inside.insert(index) }
            }
            for index in program.starts.indices
            where reads[index].entered && !ground.others.contains(index) && !middledFunctions.contains(index)
                && !inside.contains(index) {
                let start = program.starts[index]
                let body = program.body(index)
                let exits = reads[index].rejected
                guard try givesFrameBack(body, exits, cases: { address in
                    jumps[address]?.targets
                        ?? (openSwitches.contains(address) ? open[address]?.cases.sorted() ?? [] : [])
                }) else { continue }
                let tails = reads[index].tails.union(exits)
                let opened = enteredFunctions.subtracting([index])
                transparentSites = [:]
                refused = SCRefusalContext()
                var sites = reads[index].sites
                try findPairs(&sites, tails, body, start, reads[index].uses, &flow, program: program,
                              stubs: ground.stubSymbols)
                for site in sites {
                    try resolver.work.add(values: 1)
                    guard let position = rowAt[site.address] else { continue }
                    let given = try call(site, start, sites, tails, body, reads[index].uses, opened, program, &flow,
                                         stubs: ground.stubSymbols)
                    // A row that stays unknown is given only where it states something of the call.
                    guard let found = SwiftLikely(tailCall: given.json, at: exits.sorted()) else { continue }
                    likely.append((position, found))
                }
            }
        } catch is SwiftMetadataRefusal {
            likely = []
        }
        resolver.work = work
        transparentSites = transparent
        refused = SCRefusalContext()
        return likely
    }

    /// §8.1: puts the `likely` of each assumption on its rows, in the order given. The rows of one whose keys take the
    /// document over a limit lose them again; those already there stay.
    private mutating func stateLikely(_ kinds: [[SCLikely]]) {
        for kind in kinds where !kind.isEmpty {
            for found in kind { result.calls[found.row].likely = found.likely }
            result.counts.likely += kind.count
            var items = 0, strings = 0
            result.json.measure(items: &items, strings: &strings)
            if items > SMBudget.items || strings > SMBudget.strings {
                for found in kind { result.calls[found.row].likely = nil }
                result.counts.likely -= kind.count
            }
        }
    }

    /// The row of a site of a function with no other entry.
    private mutating func call(_ site: SCSite, _ start: UInt64, _ sites: [SCSite], _ tails: Set<UInt64>,
                               _ body: SDBody, _ uses: SCUses, _ entered: Set<Int>, _ program: SDProgram,
                               _ flow: inout SCFlow, stubs: [UInt64: String]) throws -> SwiftSlotCalls.Call {
        if site.form == "br", let jump = tableJumps[site.address] {
            var call = SwiftSlotCalls.Call(address: site.address, function: start, form: site.form)
            call.state = "jumpTable"
            call.jumpTable = jump.table
            call.targets = jump.text
            return call
        }
        var call = try row(site, start, open: flow.openSwitches.contains(site.address), uses, &flow)
        call.tailCall = tails.contains(site.address)
        // §4, in the words alone: after every other rule.
        if call.state == "unknown" && !flow.openSwitches.contains(site.address),
           call.reason == "untracked" || call.reason == "noTable" || call.reason == "untypedTable" {
            statedByWords(&call, site, start, sites, body, flow, stubs: stubs)
        }
        if call.reason == "untracked" || call.reason == "noTable"
            || call.state == "function" && call.closed == false {
            if refused.function != start {
                refused = SCRefusalContext(function: start)
                for other in sites where !other.isJump || tails.contains(other.address) {
                    refused.calls[other.address] = other
                }
            }
            call.refusal = try refusal(site, start, body, uses, entered, program, &flow, stubs: stubs)
        }
        return call
    }

    /// §4 and §8: makes the row `indicated` when the words of its block say that it calls a value witness on
    /// what the last call returned, and states that call.
    private func statedByWords(_ call: inout SwiftSlotCalls.Call, _ site: SCSite, _ start: UInt64, _ sites: [SCSite],
                               _ body: SDBody, _ flow: SCFlow, stubs: [UInt64: String]) {
        guard let index = body.index(of: site.address),
              let found = flow.leftInX0(body, index, flow.led[start] ?? [], site) else { return }
        let place = body.address(found.call)
        var source = SwiftSlotCalls.Convention.Source(root: "result")
        var known = false
        if let target = body.instructions[found.call].effect?.target {
            if let symbol = stubs[target] { source.symbol = symbol } else { source.function = target }
            known = true
        } else if let held = sites.first(where: { $0.address == place })?.target.term {
            if case .imported(let symbol) = flow.terms[held] { source.symbol = symbol.string; known = true }
            if case .address(let address) = flow.terms[held] { source.function = address; known = true }
        }
        call.reason = nil
        call.state = "indicated"
        call.table = "valueWitness"
        call.basis = "metadataPassed"
        call.offset = found.offset
        call.role = SCBuilding.roles[found.offset]?.role
        call.metadataFrom = source
        call.metadataAt = place
        call.metadataFromReason = known ? nil : "calleeUnknown"
    }

    /// §3: the async function pointer records that F or D proves, each with its function in this image.
    private func asynchronousRecords(_ program: SDProgram) -> [UInt64: UInt64] {
        let starts = Set(program.starts)
        var found = staticRecords
        for function in functions.writtenFunctions {
            if let record = function.asyncRecord, let f = function.function { found[record, default: []].insert(f) }
        }
        // A record that two proofs give two functions names none.
        return found.compactMapValues { $0.count == 1 && starts.contains($0.first!) ? $0.first : nil }
    }

    /// The functions that consist of the words of the mangled name helper.
    private mutating func mangledNameHelpers(_ program: SDProgram, stubs: [UInt64: String]) throws -> Set<UInt64> {
        var result = Set<UInt64>()
        let arm64e = metadata.image.architecture == "arm64e"
        for index in program.starts.indices {
            try resolver.work.add(1)
            if scIsMangledNameHelper(program.body(index), arm64e: arm64e, call: { stubs[$0] }) {
                result.insert(program.starts[index])
            }
        }
        return result
    }

    /// §3: whether a `BR` form has the target of a witness jump in a function that has released its frame.
    private func isWitnessJump(_ site: SCSite, _ flow: SCFlow) -> Bool {
        guard case .load(let table, _, let offset, _) = flow.terms[site.target.term],
              case .load(_, _, -8, _) = flow.terms[table], SCTerms.witnesses.contains(offset) else { return false }
        return site.released
    }

    /// The functions that F gives an `asyncRecord` or lists as async parts.
    private func asynchronousFunctions() -> Set<UInt64> {
        var result = Set(functions.writtenFunctions.compactMap { $0.asyncRecord == nil ? nil : $0.function })
        for list in [functions.asyncEntries, functions.asyncReturns, functions.asyncContinuations] {
            result.formUnion(list.compactMap(\.function.function))
        }
        return result
    }

    /// The number of types that each metadata accessor of this image takes in x1 and behind it: none when it
    /// takes more than three generic arguments, which then are behind a pointer.
    private func genericAccessors(_ accessors: [UInt64: SCType?]) -> [UInt64: Int] {
        var result: [UInt64: Int] = [:]
        for type in metadata.types {
            // The arguments of §5.1 are those of a struct or an enum.
            guard type.kind == "struct" || type.kind == "enum",
                  let accessor = type.accessor, accessors[accessor] != nil, let context = type.generic,
                  !type.declined.contains(where: { $0.hasPrefix("generic:") }),
                  context.parameters.allSatisfy({ $0.kind == "type" }),
                  context.requirements.allSatisfy({
                      $0.declined == "objcProtocolReference" || $0.declined == nil && $0.protocol?.declined == nil
                  })
            else { continue }
            let parameters = context.parameters.count { $0.key }
            let witnesses = context.requirements.count {
                $0.kind == "conformance" && $0.key && $0.declined != "objcProtocolReference"
            }
            if parameters + witnesses <= 3 { result[accessor] = parameters }
        }
        return result
    }

    private mutating func index() throws {
        for type in slots.types { types[type.address] = type }
        for type in metadata.types {
            // Of a type that comes from C the runtime keeps one metadata record for all images that carry one,
            // so its tables need not be the ones in use either.
            if type.traits.contains("generic")
                || type.kind != "class" && type.traits.contains("foreignInitialization") {
                generic.insert(type.address)
            }
            if let accessor = type.accessor { accessorOfType[type.address] = accessor }
            guard type.kind == "struct" || type.kind == "enum", let context = type.generic,
                  !type.declined.contains(where: { $0.hasPrefix("generic:") }),
                  context.parameters.allSatisfy({ $0.kind == "type" }),
                  // A requirement that M could not read, or whose protocol it could not, may or may not have
                  // an argument.
                  context.requirements.allSatisfy({
                      $0.declined == "objcProtocolReference" || $0.declined == nil && $0.protocol?.declined == nil
                  })
            else { continue }
            try resolver.work.add(values: context.parameters.count + context.requirements.count)
            arguments[type.address] = SCArguments(
                parameters: context.parameters.count { $0.key },
                witnesses: context.requirements.count {
                    $0.kind == "conformance" && $0.key && $0.declined != "objcProtocolReference"
                })
        }
        tables.all = slots.tables
        for slot in slots.slots {
            try resolver.work.add(values: 1)
            tables.slots["\(slot.tableKind) \(slot.table)", default: []].append(slot)
        }
        for (position, table) in slots.tables.enumerated() {
            try resolver.work.add(values: 1 + table.chain.count)
            switch table.kind {
            case "class", "runtimeClass":
                guard let type = table.type else { continue }
                tables.ofClass[type, default: []].append(position)
                tables.family[type, default: []].insert(type)
                for behind in table.chain { tables.family[behind, default: []].insert(type) }
            case "valueWitness": tables.valueWitness[table.address] = position
            case "protocolWitness":
                if table.state == "proven" { tables.protocolWitness[table.address, default: []].append(position) }
            default: break
            }
        }
    }

    private func isHierarchyKnown() -> Bool {
        for table in slots.tables where table.kind == "class" || table.kind == "runtimeClass" {
            if table.state != "proven" || table.chainBroken { return false }
            if let outside = table.outside, !imports.contains(Array(outside.utf8)), !SMBytes.begins(outside, "So") {
                return false
            }
        }
        return !slots.sections.contains { section in
            (section.name == "__swift5_types" || section.name == "__swift5_types2")
                && (!section.declined.isEmpty || section.read < section.records)
        }
    }

    func isExported(_ type: UInt64) -> Bool {
        guard let exports else { return true }
        var addresses = [type]
        addresses += types[type]?.metadata ?? []
        for position in tables.ofClass[type] ?? [] where tables.all[position].kind == "class" {
            addresses.append(tables.all[position].address)
        }
        if let accessor = accessorOfType[type] { addresses.append(accessor) }
        return addresses.contains { exports[$0] != nil }
    }

    // MARK: Other entries and words outside functions

    static func function(containing address: UInt64, _ program: SDProgram, _ end: UInt64) -> Int? {
        var low = 0, high = program.starts.count
        while low < high {
            let middle = (low + high) / 2
            if program.starts[middle] <= address { low = middle + 1 } else { high = middle }
        }
        return low > 0 && address < end ? low - 1 : nil
    }

    /// The functions that another function or the unwinder can enter at any word.
    private mutating func otherEntries(_ program: SDProgram, end: UInt64, handled: Set<Int>) throws -> Set<Int> {
        var found = Set<Int>()
        for index in program.starts.indices {
            let body = program.body(index)
            try resolver.work.add(body.instructions.count)
            for instruction in body.instructions {
                guard let effect = instruction.effect, let target = effect.target,
                      effect.kind == .branch || effect.kind == .branchIf || effect.kind == .call,
                      let other = Self.function(containing: target, program, end),
                      other != index || effect.kind == .call, program.starts[other] != target else { continue }
                found.insert(other)
            }
        }
        found.formUnion(handled)
        return found
    }

    /// The functions for which the unwind data names a handler table: every one when the index cannot be read
    /// and the image has such tables.
    private mutating func handledFunctions(_ program: SDProgram, end: UInt64) throws -> Set<Int> {
        if let handled = try SCImage.handled(image, &resolver.work) {
            return Set(handled.compactMap { Self.function(containing: $0, program, end) })
        }
        let tables = image.sections.contains { $0.name == Array("__gcc_except_tab".utf8) && $0.size > 0 }
        return tables ? Set(program.starts.indices) : []
    }

    /// §3: nothing states an address in the function from `start` to `end` but its start, and no word of its own
    /// gives that start as a value. A statement of the words in `silent` alone states nothing.
    /// The words of a callee that the flow of the function walks through count like its own.
    private mutating func isClosedInside(_ index: Int, _ start: UInt64, _ end: UInt64, _ silent: Set<UInt64>,
                                         _ flow: inout SCFlow) throws -> Bool {
        guard entriesReadable else { return false }
        // A return address that becomes a value is asked only of a function with a `BR` form.
        if flow.program.body(index).instructions.contains(where: { $0.effect?.kind == .branchRegister }),
           try flow.program.returnBecomesValue(index, &resolver.work) { return false }
        var low = 0, high = stated.count
        while low < high {
            let middle = (low + high) / 2
            if stated[middle].address < start { low = middle + 1 } else { high = middle }
        }
        while low < stated.count, stated[low].address < end {
            try resolver.work.add(values: 1)
            let words = stated[low].words
            if stated[low].address == start {
                if words.contains(where: { $0 >= start && $0 < end && !silent.contains($0) }) { return false }
                let outside = words.filter { ($0 < start || $0 >= end) && !silent.contains($0) }
                if !outside.isEmpty {
                    let walked = try flow.walkedFrom(index, &resolver)
                    try resolver.work.add(values: outside.count * walked.count)
                    if outside.contains(where: { word in walked.contains { $0.contains(word) } }) { return false }
                }
            } else if words.isEmpty || !words.allSatisfy(silent.contains) {
                return false
            }
            low += 1
        }
        return true
    }

    /// Every word at a multiple of 4 of the code sections, stubs and data words left out, once, with its address
    /// and whether a function holds it.
    mutating func codeWords(_ program: SDProgram, _ end: UInt64, _ data: [(start: UInt64, end: UInt64)],
                                    _ body: (UInt32, UInt64, Bool) -> Void) throws {
        var seen: [(low: UInt64, high: UInt64)] = []  // ascending ranges that do not touch
        for section in image.sections where section.flags & 0x8000_0400 != 0 && section.flags & 0xff != 8 {
            guard section.size >= 4, let region = image.region(section.address) else { continue }
            let length = min(section.size, UInt64(region.available))
            try resolver.work.add(Int(length) + seen.count)
            let start = section.address, limit = start + length
            var low = 0, high = seen.count
            while low < high {
                let middle = (low + high) / 2
                if seen[middle].high < start { low = middle + 1 } else { high = middle }
            }
            var next = low, at = start, whole = (low: start, high: limit)
            func visit(until stop: UInt64) {
                for address in stride(from: at + (4 - at % 4) % 4, to: stop, by: 4)
                where limit - address >= 4 && !SCImage.isData(address, data) {
                    body(image.u32(file: region.offset + Int(address - start)), address,
                         Self.function(containing: address, program, end) != nil)
                }
            }
            while next < seen.count, seen[next].low <= limit {
                if seen[next].low > at { visit(until: seen[next].low) }
                at = max(at, seen[next].high)
                whole = (min(whole.low, seen[next].low), max(whole.high, seen[next].high))
                next += 1
            }
            if at < limit { visit(until: limit) }
            seen.replaceSubrange(low..<next, with: [whole])
        }
    }

    mutating func countOutside(_ program: SDProgram, end: UInt64,
                                       data: [(start: UInt64, end: UInt64)]) throws {
        var count = 0
        try codeWords(program, end, data) { word, _, inside in
            if !inside && SCSite.form(word) != nil { count += 1 }
        }
        result.counts.outsideFunctions = count
    }

    // MARK: Receivers and value witnesses (§5, §5.1)

    private mutating func findReceivers(_ program: SDProgram, end: UInt64, data: [(start: UInt64, end: UInt64)],
                                        uses: [SDCode.Use], pointers: [(slot: UInt64, target: UInt64)],
                                       pointerSlots: [UInt64], summed: Set<UInt64>) throws {
        var declared: [UInt64: (count: Int, receiver: SCReceiver?)] = [:]
        var other = Set<UInt64>()
        var entries: [(low: UInt64, high: UInt64)] = []
        for type in functions.types {
            try resolver.work.add(values: 1 + type.methods.count + type.overrides.count)
            for method in type.methods {
                entries.append((method.address, method.address &+ 8))
                guard let f = method.function.function else { continue }
                let receiver = method.kind.map { $0 != "init" } == true
                    ? SCReceiver(type: type.address, instance: method.instance) : nil
                declared[f] = ((declared[f]?.count ?? 0) + 1, receiver)
            }
            for entry in type.overrides {
                entries.append((entry.address, entry.address &+ 12))
                guard let f = entry.function.function else { continue }
                let receiver = entry.kind.map { $0 != "init" } == true
                    ? SCReceiver(type: type.address, instance: entry.instance) : nil
                declared[f] = ((declared[f]?.count ?? 0) + 1, receiver)
            }
            for held in [type.accessor, type.completion] { if let f = held?.function { other.insert(f) } }
        }
        for type in metadata.types { if let accessor = type.accessor { other.insert(accessor) } }
        for item in functions.protocols {
            try resolver.work.add(values: 1 + item.defaults.count)
            for entry in item.defaults { if let f = entry.function.function { other.insert(f) } }
        }
        for item in functions.conformances {
            try resolver.work.add(values: 1 + item.witnesses.count + item.resilientWitnesses.count)
            for entry in item.witnesses { if let f = entry.function.function { other.insert(f) } }
            for entry in item.resilientWitnesses { if let f = entry.function.function { other.insert(f) } }
        }
        var witnessed = Set<UInt64>()
        for slot in slots.slots where slot.tableKind == "valueWitness" {
            if let f = slot.function { witnessed.insert(f) }
        }

        /// The address and, when it is a record, what its word leads to.
        func led(_ address: UInt64) -> [UInt64] {
            guard image.isMapped(address, 4), let value = try? image.word(address) else { return [address] }
            return [address, address &+ UInt64(bitPattern: Int64(Int32(bitPattern: value)))]
        }
        /// The extents of the proven tables of one kind of S, with `more`, joined.
        func joined(_ kind: String, _ more: [(low: UInt64, high: UInt64)]) -> [(low: UInt64, high: UInt64)] {
            var extents = more
            for table in slots.tables where table.kind == kind && table.state == "proven" {
                // S states no start for a value witness table: its words begin at its address.
                let low = table.start ?? (kind == "valueWitness" ? table.address : nil)
                if let low, let high = table.end { extents.append((low, high)) }
            }
            extents.sort { $0.low < $1.low }
            var found: [(low: UInt64, high: UInt64)] = []
            for extent in extents {
                if let last = found.last, extent.low <= last.high {
                    found[found.count - 1].high = max(last.high, extent.high)
                } else {
                    found.append(extent)
                }
            }
            return found
        }
        func holds(_ extents: [(low: UInt64, high: UInt64)], _ slot: UInt64) -> Bool {
            var low = 0, high = extents.count
            while low < high {
                let middle = (low + high) / 2
                if extents[middle].high <= slot { low = middle + 1 } else { high = middle }
            }
            return low < extents.count && extents[low].low <= slot
        }
        let classWords = joined("class", entries), witnessWords = joined("valueWitness", [])
        /// What a pointer slot outside those words leads to, for a receiver and for a value witness, and what
        /// code states or branches to.
        var pointed = Set<UInt64>(), pointedBesides = Set<UInt64>(), taken = Set<UInt64>()
        /// Every address that a pointer slot or the code gives, for §5.2.
        var reached = Set<UInt64>()
        var named: [SCStated] = []
        for pointer in pointers {
            try resolver.work.add(values: 1)
            named.append(SCStated(address: pointer.target, words: []))
            let receiverWord = holds(classWords, pointer.slot), witnessWord = holds(witnessWords, pointer.slot)
            let targets = led(pointer.target)
            reached.formUnion(targets)
            if !receiverWord { pointed.formUnion(targets) }
            if !witnessWord { pointedBesides.formUnion(targets) }
        }
        var held: [UInt64: UInt64] = [:]
        for pointer in pointers { held[pointer.slot] = pointer.target }
        for use in uses {
            let address = use.address
            try resolver.work.add(values: 1)
            named.append(SCStated(address: address, words: [use.from]))
            // A use of a pointer slot gives what the slot resolves to.
            if let target = held[address] { named.append(SCStated(address: target, words: [use.from])) }
            taken.formUnion(led(address))
        }
        for index in program.starts.indices {
            let body = program.body(index)
            try resolver.work.add(body.instructions.count)
            for instruction in body.instructions where !instruction.isData {
                if instruction.word & 0x9f00_0000 == 0x1000_0000, let value = instruction.effect?.value {
                    taken.formUnion(led(value))
                }
            }
        }
        // The sums of an `ADRP` and an `ADD` that its page reaches, which §5.1 to §5.3 take.
        try resolver.work.add(values: summed.count)
        for sum in summed { taken.formUnion(led(sum)) }
        reached.formUnion(taken)
        /// What code gives the address of, a function or a record of one.
        var coded = taken
        var targeted: [UInt64: (within: Set<Int>, outside: Bool)] = [:]
        var given: [(value: UInt64, word: UInt64)] = []
        var direct: [UInt64: [(at: UInt64, holder: Int?)]] = [:]
        try codeWords(program, end, data) { word, address, _ in
            if word & 0x9f00_0000 == 0x1000_0000, let value = ARM64Effect.decode(word, at: address)?.value {
                given.append((value, address))
            }
            guard let effect = ARM64Effect.decode(word, at: address), let target = effect.target,
                  effect.kind == .branch || effect.kind == .branchIf || effect.kind == .call else { return }
            let holder = Self.function(containing: address, program, end)
            direct[target, default: []].append((address, holder))
            if let holder { targeted[target, default: ([], false)].within.insert(holder) }
            else { targeted[target, default: ([], false)].outside = true }
            // A branch of the function itself does not count.
            let own = holder.map { program.starts[$0] == target } ?? false
            if !own { taken.insert(target) }
        }
        branchesTo = direct
        // §5.2 condition 1: the lowest pointer slot that leads to a function or a record of it, else the
        // lowest ADR.
        for (value, word) in given {
            for target in led(value) { waysIn[target] = min(word, waysIn[target] ?? word) }
        }
        var slotted: [UInt64: UInt64] = [:]
        for pointer in pointers {
            for target in led(pointer.target) { slotted[target] = min(pointer.slot, slotted[target] ?? pointer.slot) }
        }
        waysIn.merge(slotted) { _, slot in slot }
        for (value, word) in given {
            named.append(SCStated(address: value, words: [word]))
            reached.formUnion(led(value))
            coded.formUnion(led(value))
        }

        codeGiven = coded
        try resolver.work.add(values: named.count)
        stated = named

        // The async functions of F are declared as well.
        var recorded = Set<UInt64>()
        for list in [functions.asyncEntries, functions.asyncReturns, functions.asyncContinuations] {
            try resolver.work.add(values: list.count)
            for part in list { if let f = part.function.function { recorded.insert(f) } }
        }

        // §5.4: the first condition of §5.2 that a function fails, for those that fail one of the first four.
        var open: [UInt64] = []
        let entryAddresses = entryPoints()
        for f in program.starts {
            try resolver.work.add(values: 1)
            if declared[f] != nil || recorded.contains(f) || other.contains(f) || witnessed.contains(f)
                || reached.contains(f) {
                notInternal[f] = 1
            } else if exports == nil || exports?[f] != nil || entryAddresses?.contains(f) != false {
                // Without a trie no function passes condition 2.
                notInternal[f] = 2
            } else {
                open.append(f)
            }
        }
        // Condition 3 also counts a word from the last address that the image states before it.
        var relative = Set(named.map(\.address)).union(summed)
        if let exports { relative.formUnion(exports.keys) }
        relative.formUnion(try symbolValues())
        try resolver.work.add(values: relative.count)
        let tableStarts = relative.sorted()
        for (f, word) in try worded(Set(open), program, end, data, named: tableStarts) {
            notInternal[f] = 3
            failingWords[f] = word
        }
        if !entriesReadable { for f in open where notInternal[f] == nil { notInternal[f] = 4 } }

        guard let exports, entriesReadable else { return }
        for (f, entry) in declared {
            guard entry.count == 1, let receiver = entry.receiver, !other.contains(f), !witnessed.contains(f),
                  !taken.contains(f), !pointed.contains(f), exports[f] ?? 0 <= 1 else { continue }
            receivers[f] = receiver
        }
        try findSelfArguments(program, end, data, pointerSlots: pointerSlots)
        let free = witnessed.filter {
            declared[$0] == nil && !other.contains($0) && !taken.contains($0) && !pointedBesides.contains($0)
                && exports[$0] ?? 0 <= 1
        }
        try findValueWitnesses(free)

        // §5.2: internal functions, but for the other entries of their callers.
        guard entriesReadable, let entries = entryPoints() else { return }
        var candidates: [UInt64: Set<Int>] = [:]
        for f in program.starts {
            try resolver.work.add(values: 1)
            guard declared[f] == nil, !recorded.contains(f), !other.contains(f), !witnessed.contains(f), !reached.contains(f),
                  exports[f] == nil, !entries.contains(f), let found = targeted[f], !found.outside else { continue }
            candidates[f] = found.within
        }
        for f in try worded(Set(candidates.keys), program, end, data, named: tableStarts).keys { candidates[f] = nil }
        callers = candidates

        // §5.3, box destroyers: named by box records, and entered from nowhere that the image shows.
        let records = try boxRecords(pointers, Set(pointerSlots), program)
        let recordSlots = Set(records.map(\.slot))
        var boxed = Set(records.map(\.destroyer)).filter {
            declared[$0] == nil && !recorded.contains($0) && !other.contains($0) && !witnessed.contains($0)
                && !coded.contains($0)
                && targeted[$0] == nil && exports[$0] == nil && !entries.contains($0)
        }
        for pointer in pointers where !recordSlots.contains(pointer.slot) {
            try resolver.work.add(values: 1)
            boxed.subtract(led(pointer.target))
        }
        boxed.subtract(try worded(boxed, program, end, data, but: pointerSlots.sorted()).keys)
        var bindings: [UInt64: [Int64]] = [:]
        for record in records where boxed.contains(record.destroyer) {
            let numbers: [Int64]
            if let known = bindings[record.descriptor] {
                numbers = known
            } else {
                numbers = try metadataBindings(record.descriptor)
                bindings[record.descriptor] = numbers
            }
            try resolver.work.add(values: 1 + numbers.count)
            let words = Set(numbers.map { record.offset + 8 * $0 })
            destroyers[record.destroyer] = destroyers[record.destroyer].map { $0.intersection(words) } ?? words
        }
    }

    /// §5.2, condition 6: of the functions that meet the first five, each with the functions that hold its calls,
    /// those with a call in a function that is none of these or in one that is found here: the least set.
    private mutating func ledInto(_ called: [UInt64: Set<Int>], _ starts: [UInt64]) throws -> Set<UInt64> {
        var found = Set<UInt64>()
        var goes: [UInt64: [UInt64]] = [:]
        for (function, holders) in called {
            try resolver.work.add(values: 1 + holders.count)
            for index in holders {
                if called[starts[index]] == nil { found.insert(function) }
                else { goes[starts[index], default: []].append(function) }
            }
        }
        var waiting = Array(found)
        while let caller = waiting.popLast() {
            for function in goes[caller] ?? [] where found.insert(function).inserted { waiting.append(function) }
        }
        return found
    }

    /// The values of the symbols of `LC_SYMTAB` that are in a section.
    private mutating func symbolValues() throws -> [UInt64] {
        var offset = 32
        var values: [UInt64] = []
        for _ in 0..<Int(image.u32(file: 16)) {
            let command = image.u32(file: offset), size = Int(image.u32(file: offset + 4))
            if command == 0x2, size >= 24 {
                let table = Int(image.u32(file: offset + 8)), count = Int(image.u32(file: offset + 12))
                if table <= image.bytes.count, count <= (image.bytes.count - table) / 16 {
                    try resolver.work.add(count)
                    for index in 0..<count {
                        let at = table + 16 * index
                        let type = image.bytes[at + 4]
                        if type & 0xe0 == 0 && type & 0x0e == 0x0e { values.append(image.u64(file: at + 8)) }
                    }
                }
            }
            offset += size
        }
        return values
    }

    /// The addresses of the entries that the `LC_MAIN`s state; nil with an `LC_UNIXTHREAD`, an
    /// `LC_ROUTINES_64` or a table of function variants, which names entries that no export says.
    func entryPoints() -> Set<UInt64>? {
        var offset = 32
        var entries = Set<UInt64>()
        for _ in 0..<Int(image.u32(file: 16)) {
            let command = image.u32(file: offset), size = Int(image.u32(file: offset + 4))
            // LC_UNIXTHREAD and LC_ROUTINES_64 name code that is run without a branch.
            if command == 0x5 || command == 0x1a || command == 0x37 || command == 0x38 { return nil }
            if command == 0x8000_0028, size >= 16 { entries.insert(image.imageBase &+ image.u64(file: offset + 8)) }
            offset += size
        }
        return entries
    }

    /// The functions that a signed 32-bit word outside the code words leads to, each with the lowest such word,
    /// from its own address or from
    /// `imageBase`, and from the last of `named`, ascending, that stands at or before the word in its section.
    /// A word that holds a byte of one of `slots`, or stands at one of `left`, is not asked.
    mutating func worded(_ candidates: Set<UInt64>, _ program: SDProgram, _ end: UInt64,
                         _ data: [(start: UInt64, end: UInt64)],
                         but slots: [UInt64] = [], except left: Set<UInt64> = [],
                         named: [UInt64] = []) throws -> [UInt64: UInt64] {
        var found: [UInt64: UInt64] = [:]
        if candidates.isEmpty { return found }
        try signedWords(data, but: slots, named: named) { at, target in
            if candidates.contains(target) && !left.contains(at) { found[target] = min(at, found[target] ?? at) }
        }
        return found
    }

    /// Every signed 32-bit word outside the code words, but those that hold a byte of one of `slots`, with what
    /// it leads to from its own address and from `imageBase`. With `behind`, the words and sums are those that §3
    /// has for *leading behind a start*.
    mutating func signedWords(_ data: [(start: UInt64, end: UInt64)], but slots: [UInt64], named: [UInt64] = [],
                              fromBase: Bool = true, behind: Bool = false,
                              _ found: (_ at: UInt64, _ target: UInt64) -> Void) throws {
        /// Whether the four bytes hold a byte of a pointer slot.
        func isPointer(_ address: UInt64) -> Bool {
            var low = 0, high = slots.count
            while low < high {
                let middle = (low + high) / 2
                if slots[middle] < address && address - slots[middle] >= 8 { low = middle + 1 } else { high = middle }
            }
            return low < slots.count && (slots[low] <= address || slots[low] - address < 4)
        }
        let typeref = Array("__swift5_typeref".utf8)
        // What the unwinder is told about the functions leads to none of them.
        let text = Array("__TEXT".utf8), unwinder = [Array("__unwind_info".utf8), Array("__eh_frame".utf8)]
        for section in image.sections where !(section.segmentName == text && unwinder.contains(section.name)) {
            let mangled = section.name == typeref
            // Stubs hold code, too. `__swift5_typeref` is read whatever its flags say.
            if !mangled && section.flags & 0x8000_0400 != 0 { continue }
            let everywhere = mangled && !behind
            guard section.size >= 4, let region = image.region(section.address) else { continue }
            let length = Int(min(section.size, UInt64(region.available)))
            if length < 4 { continue }
            try resolver.work.add(named.isEmpty ? length : 2 * length)
            let first = everywhere ? 0 : Int((4 - section.address % 4) % 4)
            var names: [Range<Int>] = [], name = 0
            if mangled && behind {
                try resolver.work.add(length)
                names = SCNames.read(length) { image.bytes[region.offset + $0] }
            }
            for position in stride(from: first, through: length - 4, by: everywhere ? 1 : 4) {
                if SCNames.holds(names, position, &name) { continue }
                let value = UInt64(bitPattern: Int64(Int32(bitPattern: image.u32(file: region.offset + position))))
                let at = section.address &+ UInt64(position)
                let own = ownWords.contains(at)
                for target in own || !fromBase ? [at &+ value] : [at &+ value, image.imageBase &+ value]
                where (!behind || target % 4 == 0) && !isPointer(at) {
                    found(at, target)
                }
                var low = 0, high = named.count
                while low < high {
                    let middle = (low + high) / 2
                    if named[middle] <= at { low = middle + 1 } else { high = middle }
                }
                if !own, low > 0, named[low - 1] >= section.address, !isPointer(at) { found(at, named[low - 1] &+ value) }
            }
        }
    }

    /// §5.1: of the functions that pass the other conditions, those whose slots are all of one role.
    private mutating func findValueWitnesses(_ free: Set<UInt64>) throws {
        /// The one type of each value witness table; nil when it has none or several.
        var named: [UInt64: UInt64?] = [:]
        for table in slots.tables where table.kind == "valueWitness" {
            try resolver.work.add(values: 1 + table.types.count)
            let one = table.types.count == 1 ? table.types[0] : nil
            if let known = named[table.address], known != one { named[table.address] = .some(nil) }
            else { named[table.address] = .some(one) }
        }
        var found: [UInt64: [SwiftDispatchSlots.Slot]] = [:]
        for slot in slots.slots {
            try resolver.work.add(values: 1)
            if let f = slot.function, free.contains(f) { found[f, default: []].append(slot) }
        }
        for (f, rows) in found {
            try resolver.work.add(values: rows.count)
            guard let role = rows[0].role, let register = Self.metadataRegisters[role],
                  rows.allSatisfy({ $0.state == "proven" && $0.tableKind == "valueWitness" && $0.role == role })
            else { continue }
            var types = Set<UInt64?>()
            for row in rows { types.insert(named[row.table] ?? nil) }
            valueWitnesses[f] = SCWitness(register: register, type: types.count == 1 ? types.first ?? nil : nil)
        }
    }

    /// The register that holds the metadata of the value's type, by role.
    private static let metadataRegisters: [String: Int] = [
        "destroy": 1, "getEnumTag": 1, "destructiveProjectEnumData": 1,
        "initializeBufferWithCopyOfBuffer": 2, "initializeWithCopy": 2, "assignWithCopy": 2,
        "initializeWithTake": 2, "assignWithTake": 2, "getEnumTagSinglePayload": 2, "destructiveInjectEnumTag": 2,
        "storeEnumTagSinglePayload": 3,
    ]

    // MARK: Order and counts

    mutating func finish() {
        result.calls.sort { $0.address < $1.address }
        result.counts.sites = result.calls.count
        // §8: in an image whose pointers were not read, no call was looked at with its tables.
        if result.image.pointers.declined != nil {
            for index in result.calls.indices
            where !["proven", "convention", "function", "indicated", "jumpTable"].contains(result.calls[index].state) {
                result.calls[index].reason = "pointersNotRead"
            }
        }
        count()
    }

    /// Adds what the rows say to the counts, which have none of it yet.
    mutating func count() {
        for call in result.calls {
            if let signed = call.signed { result.counts.signed[signed.key, default: [:]][call.form, default: 0] += 1 }
            result.counts.state[call.state, default: 0] += 1
            if let reason = call.reason { result.counts.reason[reason, default: 0] += 1 }
            if call.state == "proven", let table = call.table { result.counts.table[table, default: 0] += 1 }
            if call.state == "function" {
                if let kind = call.call {
                    // A context row counts apart from the other `swift` rows.
                    result.counts.function[call.contextBy == nil ? kind : "swiftContext", default: 0] += 1
                }
                if call.closed == true { result.counts.functionClosed += 1 }
                if call.closed == false { result.counts.functionOpen += 1 }
                if call.complete == true { result.counts.functionComplete += 1 }
            } else if let closed = call.closed {
                if closed { result.counts.closed += 1 } else { result.counts.open += 1 }
            }
        }
    }
}
