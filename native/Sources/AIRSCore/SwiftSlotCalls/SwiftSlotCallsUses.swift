/// §5.3, the uses of metadata on the paths of a function, and §3, the loads that are once and the mangled name
/// helper.

/// The blocks of one function with the edges of its flow.
struct SCGraph {
    var start: UInt64 = 0
    var count = 0
    /// The first position of each block, ascending.
    var starts: [Int] = []
    var successors: [[Int]] = []
    /// Whether a path ends in the block: a return, a tail call, a word without a successor or a branch that
    /// the flow cannot follow.
    var ends: [Bool] = []
    /// The positions of every BL and BLR form, ascending.
    var calls: [Int] = []
    /// Whether the block lies on a cycle.
    private var cyclic: [Bool] = []

    init() {}

    init(start: UInt64, starts: [Int], count: Int, successors: [[Int]], ends: [Bool], calls: [Int]) {
        self.start = start
        self.starts = starts
        self.count = count
        self.successors = successors
        self.ends = ends
        self.calls = calls
        cyclic = Self.cycles(successors)
    }

    func block(at position: Int) -> Int {
        var low = 0, high = starts.count
        while low < high {
            let middle = (low + high) / 2
            if starts[middle] <= position { low = middle + 1 } else { high = middle }
        }
        return max(low - 1, 0)
    }

    func end(of block: Int) -> Int { block + 1 < starts.count ? starts[block + 1] : count }

    /// The position of a word of this function.
    func position(of address: UInt64) -> Int? {
        guard address >= start, (address - start) / 4 < UInt64(count) else { return nil }
        return Int((address - start) / 4)
    }

    /// Whether the word at `address` lies on no cycle.
    func isOnce(_ address: UInt64) -> Bool {
        guard let position = position(of: address) else { return false }
        return !cyclic[block(at: position)]
    }

    /// The blocks that lie in a strongly connected part of more than one block or lead to themselves, found
    /// with Tarjan's walk without recursion.
    private static func cycles(_ successors: [[Int]]) -> [Bool] {
        let count = successors.count
        var result = [Bool](repeating: false, count: count)
        var index = [Int](repeating: -1, count: count), low = [Int](repeating: 0, count: count)
        var on = [Bool](repeating: false, count: count)
        var stack: [Int] = [], next = 0
        var walk: [(block: Int, edge: Int)] = []
        for root in 0..<count where index[root] < 0 {
            walk.append((root, 0))
            while let (block, edge) = walk.last {
                if edge == 0 && index[block] < 0 {
                    index[block] = next
                    low[block] = next
                    next += 1
                    stack.append(block)
                    on[block] = true
                }
                if edge < successors[block].count {
                    walk[walk.count - 1].edge += 1
                    let to = successors[block][edge]
                    if to == block { result[block] = true }
                    if index[to] < 0 { walk.append((to, 0)) }
                    else if on[to] { low[block] = min(low[block], index[to]) }
                    continue
                }
                walk.removeLast()
                if let above = walk.last { low[above.block] = min(low[above.block], low[block]) }
                if low[block] != index[block] { continue }
                let alone = stack.last == block
                while let member = stack.popLast() {
                    on[member] = false
                    if !alone { result[member] = true }
                    if member == block { break }
                }
            }
        }
        return result
    }
}

/// Which sites every path reaches through a use of one value, or leaves through one.
struct SCCovered {
    private let graph: SCGraph
    /// The positions of the uses that count behind a site, ascending and each once.
    private let behind: [Int]
    /// The positions of all uses.
    private let uses: [Int]
    /// Whether a path from the start reaches the block.
    private let live: [Bool]
    /// Whether a path from the start reaches the block without a use.
    private let open: [Bool]
    /// Whether a path from the first word of the block reaches an end or another call without a use.
    private let lost: [Bool]

    init(_ graph: SCGraph, _ positions: [Int], behind counted: [Int]) {
        self.graph = graph
        uses = Set(positions).sorted()
        let behind = Set(counted).sorted()
        self.behind = behind
        let count = graph.starts.count
        var open = [Bool](repeating: false, count: count)
        /// The blocks with no use.
        var bare = [Bool](repeating: true, count: count)
        for position in uses { bare[graph.block(at: position)] = false }
        var waiting: [Int] = []
        if count > 0 { open[0] = true; waiting = [0] }
        while let block = waiting.popLast() {
            if !bare[block] { continue }
            for to in graph.successors[block] where !open[to] {
                open[to] = true
                waiting.append(to)
            }
        }
        self.open = open
        var live = [Bool](repeating: false, count: count)
        if count > 0 { live[0] = true; waiting = [0] }
        while let block = waiting.popLast() {
            for to in graph.successors[block] where !live[to] {
                live[to] = true
                waiting.append(to)
            }
        }
        self.live = live
        var lost = [Bool](repeating: false, count: count)
        var before = [[Int]](repeating: [], count: count)
        var passes = [Bool](repeating: false, count: count)
        for block in 0..<count {
            for to in graph.successors[block] { before[to].append(block) }
            switch Self.first(graph, behind, from: graph.starts[block], in: block) {
            case .use: break
            case .call: lost[block] = true; waiting.append(block)
            case .none:
                passes[block] = true
                if graph.ends[block] { lost[block] = true; waiting.append(block) }
            }
        }
        while let block = waiting.popLast() {
            for from in before[block] where passes[from] && !lost[from] {
                lost[from] = true
                waiting.append(from)
            }
        }
        self.lost = lost
    }

    private enum First { case use, call, none }

    /// What comes first at `position` or behind it in the block.
    private static func first(_ graph: SCGraph, _ uses: [Int], from position: Int, in block: Int) -> First {
        func next(_ list: [Int]) -> Int {
            var low = 0, high = list.count
            while low < high {
                let middle = (low + high) / 2
                if list[middle] < position { low = middle + 1 } else { high = middle }
            }
            return low < list.count ? list[low] : Int.max
        }
        let use = next(uses), call = next(graph.calls), end = graph.end(of: block)
        if use < end && use <= call { return .use }
        return call < end ? .call : .none
    }

    /// Whether every path from the start to the site goes through a use, or every path from the site to an
    /// end does, before any other call.
    func covers(_ address: UInt64) -> Bool {
        guard !uses.isEmpty, let site = graph.position(of: address) else { return false }
        let block = graph.block(at: site)
        // Reached from the start, and through a use: one of the block in front of it, or on every way to it.
        if live[block] {
            let here = uses.contains { $0 >= graph.starts[block] && $0 < site }
            if here || !open[block] { return true }
        }
        // A site that jumps is an end itself.
        guard graph.calls.contains(site) else { return false }
        switch Self.first(graph, behind, from: site + 1, in: block) {
        case .use: return true
        case .call: return false
        case .none: return !graph.ends[block] && !graph.successors[block].contains { lost[$0] }
        }
    }
}

/// What a function says about the metadata that it handles.
final class SCUses {
    /// The BL and BLR words that take a term as metadata.
    let used: [(position: Int, value: SCValue, behind: Bool)]
    /// The block words, each with the table whose size word is the size of its block.
    let sized: [(position: Int, table: SCValue, behind: Bool)]
    let graph: SCGraph
    /// By the positions of the uses; one function has few sets of them.
    private var covered: [[[Int]]: SCCovered] = [:]

    init(used: [(position: Int, value: SCValue, behind: Bool)] = [],
         sized: [(position: Int, table: SCValue, behind: Bool)] = [], graph: SCGraph = SCGraph()) {
        self.used = used
        self.sized = sized
        self.graph = graph
    }

    /// The cost of the walks that `covered` still has to make for these positions.
    func cost(_ positions: [Int], behind: [Int]) -> Int {
        covered[[positions, behind]] == nil ? 1 + graph.starts.count + graph.calls.count + positions.count : 1
    }

    func covered(_ positions: [Int], behind: [Int]) -> SCCovered {
        if let known = covered[[positions, behind]] { return known }
        let result = SCCovered(graph, positions, behind: behind)
        covered[[positions, behind]] = result
        return result
    }
}

/// §3: whether the words of a function are exactly those of the mangled name helper. `call` names the stub
/// that the BL leads to.
func scIsMangledNameHelper(_ body: SDBody, arm64e: Bool, call: (UInt64) -> String?) -> Bool {
    var words = body.instructions
    guard words.count == 20 || words.count == 21, !words.contains(where: \.isData) else { return false }
    if words.count == 21 {
        guard arm64e, words[0].word == 0xd503_237f else { return false }
        words.removeFirst()
    }
    let fixed: [UInt32] = [
        0xa9be_4ff4, 0xa901_7bfd, 0x9100_43fd, 0xaa00_03f3, 0xf940_0000, 0x9240_0008, 0xf100_001f, 0xfa40_1900,
        0x5400_0120, 0xf940_0029, 0x9360_fd28, 0x8b29_c020, 0xaa08_03e1, 0xd280_0002, 0xd280_0003, 0,
        0xf900_0260, 0xa941_7bfd, 0xa8c2_4ff4, 0
    ]
    for position in 0..<19 where position != 15 && words[position].word != fixed[position] { return false }
    guard words[19].word == 0xd65f_03c0 || (arm64e && words[19].word == 0xd65f_0fff),
          words[15].word & 0xfc00_0000 == 0x9400_0000, let target = words[15].effect?.target,
          let name = call(target) else { return false }
    return name == "swift_getTypeByMangledNameInContext" || name == "swift_getTypeByMangledNameInContext2"
}
