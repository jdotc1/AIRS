/// Contract 8.12: a row that the flow of 8.10 leaves unproven is read again by the same flow with one state for
/// each kind of path through F.
extension SwiftViewTreeSlots {
    static let stateLimit = 48  // states at one block
    static let visitTotal = 6_000  // blocks read, over all states

    struct Taken: Hashable {
        let place: UInt64
        let point: Point
    }

    /// What one exit says of a place.
    enum PathEnd: Hashable {
        case notRun, lost, result
        case taken(Point)
    }

    /// What keeps two states apart. Sets and dictionaries only: no order of arrival is in it.
    struct PathKey: Hashable {
        struct Value: Hashable {
            let address: Address
            let place: UInt64
            let path: [String]
        }

        let live: Set<Value>
        let bases: [Address: Base]
        let spent, written: Set<Address>
        let unsafe: Set<Region>
        let dirty: Bool
        let made, gone: Set<UInt64>
        let taken: Set<Taken>

        init(_ state: State) {
            live = Set(state.live.map { Value(address: $0.key, place: $0.value.place, path: $0.value.path) })
            (bases, spent, written, unsafe, dirty) =
                (state.bases, state.spent, state.written, state.unsafe, state.dirty)
            (made, gone, taken) = (state.made, state.gone, state.taken)
        }
    }

    /// The claims of one function about those of its places that it can state; nil when the function is declined
    /// or has more states than the limits allow.
    mutating func readPaths(_ start: UInt64, _ listed: [UInt64: Bool],
                            _ resolver: inout SMResolver) throws -> [UInt64: (SMJSON, [String])]? {
        reset(start, listed)
        pathFlow = true
        ends = [:]
        fallen = []
        defer { pathFlow = false }
        do {
            if try !runPaths(&resolver) { return nil }
        } catch is Declined {
            return nil
        }
        var claims: [UInt64: (SMJSON, [String])] = [:]
        for place in listed.keys {
            try resolver.work.add(1 + (ends[place]?.count ?? 0))
            claims[place] = claim(place)
        }
        return claims
    }

    /// Whether every state was read.
    private mutating func runPaths(_ resolver: inout SMResolver) throws -> Bool {
        guard let graph = try graph(&resolver) else { return true }
        var states: [Int: [PathKey: State]] = [:]
        var queue: [(leader: Int, key: PathKey)] = []
        var next = 0, visits = 0, over = false

        func arrive(_ leader: Int, _ state: State, _ flow: inout SwiftViewTreeSlots,
                    _ resolver: inout SMResolver) throws {
            try resolver.work.add(values: 1 + state.live.count + state.bases.count + state.cells.count
                                  + state.written.count + state.taken.count)
            let key = PathKey(state)
            if let held = states[leader]?[key] {
                let merged = flow.meet(held, state)
                if merged == held { return }
                states[leader]?[key] = merged
            } else {
                if states[leader]?.count ?? 0 >= Self.stateLimit {
                    over = true
                    return
                }
                states[leader, default: [:]][key] = state
            }
            queue.append((leader, key))
        }

        try arrive(0, State(), &self, &resolver)
        while next < queue.count, !over {
            let (block, key) = queue[next]
            next += 1
            visits += 1
            if visits & 15 == 0 { try Task.checkCancellation() }
            if visits > Self.visitTotal { return false }
            guard var state = states[block]?[key] else { continue }
            fallen = []
            let successors = try evaluate(graph.body, block..<graph.ends[block]!, &state, &resolver)
            state.gone.formUnion(fallen)
            for successor in successors { try arrive(successor, state, &self, &resolver) }
        }
        return !over
    }

    /// A value that a destroy or a remade region removed without a reason is lost, unless a copy of it is still
    /// held or a tuple has taken one.
    func vanished(_ state: inout State, _ before: Set<UInt64>) {
        var held = Set(state.live.values.map(\.place))
        held.formUnion(state.taken.map(\.place))
        state.gone.formUnion(before.subtracting(held))
    }

    /// What one exit says of each place; `result` is the value that is the exit's result.
    mutating func judge(_ state: inout State, _ result: Live?, _ resolver: inout SMResolver) throws {
        state.gone.formUnion(fallen)
        try resolver.work.add(values: 1 + places.count + state.live.count + state.taken.count)
        var taken: [UInt64: [Point]] = [:]
        for item in state.taken { taken[item.place, default: []].append(item.point) }
        var held: [UInt64: [Address]] = [:]
        for (address, value) in state.live { held[value.place, default: []].append(address) }
        let start = Address(region: .result, constant: 0)
        for one in places {
            if !state.made.contains(one) {
                ends[one, default: []].insert(.notRun)
            } else if state.gone.contains(one)
                        || held[one] != nil && !(result?.place == one && held[one] == [start]) {
                ends[one, default: []].insert(.lost)
            } else if let points = taken[one] {
                ends[one, default: []].formUnion(points.map(PathEnd.taken))
            } else {
                ends[one, default: []].insert(result?.place == one ? .result : .lost)
            }
        }
    }

    private func claim(_ place: UInt64) -> (SMJSON, [String])? {
        let found = ends[place] ?? []
        if found.contains(.lost) || found.contains(.result) { return nil }
        let points = found.compactMap { end -> Point? in
            if case .taken(let point) = end { return point }
            return nil
        }
        guard case .slot(let value, let evidence)? = slot(of: points, conditional: found.contains(.notRun))
        else { return nil }
        return (value, evidence)
    }
}
