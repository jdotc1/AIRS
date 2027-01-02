/// Reads the function boundaries in a thin Mach-O slice. Bytes never become executable code.
public struct SwiftFunctionRegistersReader: Sendable {
    public init() {}

    public func read(_ bytes: [UInt8]) throws -> SwiftFunctionRegisters {
        let image = try SMImage(bytes)
        var metadata = SMReading(image, pointerVersion: 2)
        let identity = try metadata.document().image
        let code = try SDCodeReader(functionsIn: image, maximumWords: 8_388_608, maximumFunctions: 100_000)
        let imports = try FRImports.read(image, code: code)
        let program = FRProgram(starts: code.functionStarts, end: code.functionsEnd,
                                imports: imports, word: code.instructionWord)
        let functions = try program.functions(arm64e: identity.architecture == "arm64e")
        return try SwiftFunctionRegisters(image: identity, declined: code.declined, functions: functions)
    }
}

enum FRReason: String, Error {
    case arm64e, functionLimit, dataInCode, instruction, outsideFunction, returnState
    case notRestored, noReturn, vectorRead, callerStack, frameAddress, frameEscape
    case partialSave, uninitializedFrame, indirectBranch, indirectCall, externalCall
    case calleeUnknown, dependencyCycle, importedCall, importedResult, unknownWidth
}

/// X registers use bits 0 through 30, V registers use 32 through 63. SP has its own representation.
enum FRRegisters {
    static let link: UInt64 = 1 << 30
    static let entry: UInt64 = 0xffff_ffff_7fff_ffff
    static let inputs = entry & ~link
    static let preserved: UInt64 = 0x0000_ff00_3ff8_0000
    static let saves = preserved | link

    static func bit(_ position: Int) -> UInt64 { 1 << position }

    static func names(_ mask: UInt64, preserving: Bool) -> [String] {
        var rest = mask
        var names: [String] = []
        while rest != 0 {
            let index = rest.trailingZeroBitCount
            let prefix = index < 32 ? "x" : preserving ? "d" : "v"
            names.append(prefix + String(index % 32))
            rest &= rest - 1
        }
        return names
    }
}

/// The only callee allowed to consume an explicit address of its caller's frame (§5).
struct FRBorrow {
    let base: Int
    let offset: Int
    let width: Int
}

/// Kept privately for transfer to callers. No caller sees this until every path has settled.
struct FRSummary {
    var block: FRReason?
    var inputFailure: FRReason?
    var inputs: UInt64 = 0
    var exits: Set<UInt64> = []
    var frameEscapes = false
    var borrow: FRBorrow?
    var conditional = false
    var results = FRResults()

    static let imported = FRSummary(inputFailure: .importedCall, exits: [FRRegisters.saves],
                                    conditional: true, results: .imported)

    var kept: UInt64 {
        guard block == nil, !exits.isEmpty else { return 0 }
        return exits.reduce(FRRegisters.preserved, &)
    }

    var preservationFailure: FRReason? {
        if let block { return block }
        if exits.isEmpty { return .noReturn }
        return kept == FRRegisters.preserved ? nil : .notRestored
    }

    func row(_ address: UInt64) -> SwiftFunctionRegisters.Function {
        let given = FRRegisters.names(kept, preserving: true)
        let used = FRRegisters.names(inputs & FRRegisters.inputs, preserving: false)
        return .init(address: address, usesConvention: conditional,
                     preservation: .init(registers: given, reason: preservationFailure?.rawValue,
                                         conditional: conditional),
                     inputs: .init(registers: used, reason: (inputFailure ?? block)?.rawValue, conditional: false),
                     results: results.answers(block ?? (exits.isEmpty ? .noReturn : nil), conditional: conditional))
    }
}

/// All admitted ranges are half open. A final fragment smaller than a word cannot be entered.
struct FRRange {
    let start: UInt64
    let end: UInt64

    var count: UInt64 { (end - start) / 4 }

    func contains(_ address: UInt64) -> Bool {
        start <= address && address < end && end - address >= 4
    }
}

struct FRProgram {
    let starts: [UInt64]
    let end: UInt64
    let word: (UInt64) -> UInt32?
    let imports: Set<UInt64>
    private let index: [UInt64: Int]

    init(starts: [UInt64], end: UInt64, imports: Set<UInt64> = [], word: @escaping (UInt64) -> UInt32?) {
        self.starts = starts
        self.end = end
        self.imports = imports
        self.word = word
        // Each decoded function-start delta is strictly positive.
        index = Dictionary(uniqueKeysWithValues: starts.enumerated().map { ($0.element, $0.offset) })
    }

    func number(_ address: UInt64) -> Int? { index[address] }

    func callee(_ target: UInt64, _ finished: [FRSummary]) -> FRSummary? {
        if let i = index[target] { return finished[i] }
        return imports.contains(target) ? .imported : nil
    }

    private func bounds(_ i: Int) -> FRRange {
        FRRange(start: starts[i], end: i + 1 < starts.count ? starts[i + 1] : end)
    }

    /// Scan reachable direct edges only. A local B stays in this body, but BL to self is a dependency.
    private func dependencies(_ range: FRRange) -> Set<Int> {
        var seen: Set<UInt64> = []
        var pending = [range.start]
        var calls: Set<Int> = []
        while let pc = pending.popLast() {
            guard range.contains(pc), seen.insert(pc).inserted, let raw = word(pc),
                  let effect = ARM64Effect.decode(raw, at: pc) else { continue }
            switch effect.kind {
            case .branch:
                if let target = effect.target {
                    if range.contains(target) { pending.append(target) }
                    else if let callee = index[target] { calls.insert(callee) }
                }
                continue
            case .branchIf:
                if let target = effect.target { pending.append(target) }
            case .call:
                if let target = effect.target, let callee = index[target] { calls.insert(callee) }
            case .branchRegister, .callRegister, .return, .trap:
                continue
            default: break
            }
            pending.append(pc + 4)
        }
        return calls
    }

    /// Remove finished leaves and their incoming edges. Cycles and their dependents never enter the queue.
    func functions(arm64e: Bool) throws -> [SwiftFunctionRegisters.Function] {
        if arm64e { return starts.map { FRSummary(block: .arm64e).row($0) } }
        var callers = [[Int]](repeating: [], count: starts.count)
        var remaining = [Int](repeating: 0, count: starts.count)
        var ready: [Int] = []
        for i in starts.indices {
            let range = bounds(i)
            let dependencies: Set<Int> = range.count > 4096 ? [] : self.dependencies(range)
            for callee in dependencies { callers[callee].append(i) }
            remaining[i] = dependencies.count
            if dependencies.isEmpty { ready.append(i) }
        }

        var results = [FRSummary](repeating: FRSummary(block: .dependencyCycle), count: starts.count)
        var visits = 0
        while let i = ready.popLast() {
            let range = bounds(i)
            if range.count > 4096 {
                results[i] = FRSummary(block: .functionLimit)
            } else {
                var walk = FRWalk(range: range, program: self)
                let summary = try walk.run(results, visits: &visits)
                results[i] = summary
            }
            for caller in callers[i] {
                remaining[caller] -= 1
                if remaining[caller] == 0 { ready.append(caller) }
            }
        }
        return starts.indices.map { results[$0].row(starts[$0]) }
    }
}
