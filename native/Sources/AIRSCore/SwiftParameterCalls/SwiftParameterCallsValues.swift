/// §3 and §4: what a direct call passes, as the terms of its registers say it.

/// Why a value is not known, in the words of §3.
enum SPReason: String {
    case noFunction, otherEntry, authenticated, notTracked, context, stackArgument, loaded, result, address, other

    /// §5: whether the pointer comes from where this model does not follow it.
    var isNotFollowed: Bool {
        switch self {
        case .loaded, .context, .stackArgument, .result: true
        default: false
        }
    }
}

/// A value that a caller passes in a register.
enum SPValue: Hashable {
    case function(UInt64)
    case symbol(SMBytes)
    case null
    case parameter(Int)
    case unknown(SPReason)

    var kind: String {
        switch self {
        case .function: "function"
        case .symbol: "import"
        case .null: "null"
        case .parameter: "parameter"
        case .unknown: "unknown"
        }
    }

    private var rank: Int {
        switch self {
        case .function: 0
        case .symbol: 1
        case .null: 2
        case .parameter: 3
        case .unknown: 4
        }
    }

    /// §8: by kind, then by address, symbol, register or reason.
    static func precedes(_ first: SPValue, _ second: SPValue) -> Bool {
        switch (first, second) {
        case (.function(let a), .function(let b)): a < b
        case (.symbol(let a), .symbol(let b)): a.string.utf8.lexicographicallyPrecedes(b.string.utf8)
        case (.parameter(let a), .parameter(let b)): a < b
        case (.unknown(let a), .unknown(let b)): a.rawValue.utf8.lexicographicallyPrecedes(b.rawValue.utf8)
        default: first.rank < second.rank
        }
    }
}

/// §4: where the caller had the context word from. The order of the cases is that of §8.
enum SPKind: Int {
    case none, null, new, loaded, ownContext, argument, unpaired, unknown

    var text: String {
        switch self {
        case .none: ""
        case .null: "null"
        case .new: "new"
        case .loaded: "loaded"
        case .ownContext: "ownContext"
        case .argument: "argument"
        case .unpaired: "unpaired"
        case .unknown: "unknown"
        }
    }
}

struct SPFrom: Hashable {
    var kind: SPKind
    /// Of `argument` when the word is an `arg`; -1 for none.
    var register = -1

    static let none = SPFrom(kind: .none)

    static func precedes(_ first: SPFrom, _ second: SPFrom) -> Bool {
        (first.kind.rawValue, first.register) < (second.kind.rawValue, second.register)
    }
}

/// A value with the context that goes with it.
struct SPPass: Hashable {
    var value: SPValue
    var from: SPFrom

    static func precedes(_ first: SPPass, _ second: SPPass) -> Bool {
        first.value == second.value ? SPFrom.precedes(first.from, second.from)
            : SPValue.precedes(first.value, second.value)
    }
}

/// What the classification of a term needs, beside the building and its flow.
struct SPTerms {
    let building: SCBuilding

    /// Whether something is known of the term: a constant and a joined term are nothing known.
    static func isKnown(_ term: Int32, _ flow: SCFlow) -> Bool {
        if term == 0 || term == SCTerms.frame || flow.terms.isJoined(term) { return false }
        switch flow.terms[term] {
        case .unknown, .constant, .aligned, .frame: return false
        default: return true
        }
    }

    /// §6: the innermost terms.
    static func roots(_ term: Int32, _ flow: SCFlow) -> [SCTerm] {
        var found: [SCTerm] = []
        var waiting = [term]
        while let next = waiting.popLast() {
            let value = flow.terms[next]
            if case .either(_, _, let first, let second) = value {
                waiting.append(first)
                waiting.append(second)
            } else if let child = value.child {
                waiting.append(child)
            } else {
                found.append(value)
            }
        }
        return found
    }

    /// The values of a term of the function at `start`, by the table of §3; each once for each arm.
    func values(_ term: Int32, marked: Bool, _ start: UInt64, _ flow: SCFlow) -> [SPValue] {
        var found: [SPValue] = []
        if !Self.isKnown(term, flow) { return [.unknown(.notTracked)] }
        if marked { return [.unknown(.authenticated)] }
        var waiting = [term]
        while let next = waiting.popLast() {
            if !Self.isKnown(next, flow) { found.append(.unknown(.notTracked)); continue }
            let value = flow.terms[next]
            switch value {
            case .either(_, _, let first, let second):
                waiting.append(second)
                waiting.append(first)
                continue
            case .address(let address) where building.functionAddresses.contains(address):
                found.append(.function(address))
                continue
            case .imported(let symbol) where building.metadataImports.fixed.contains(symbol):
                found.append(.symbol(symbol))
                continue
            case .zero:
                found.append(.null)
                continue
            case .arg(let register) where register < 8:
                found.append(.parameter(register))
                continue
            case .returned:
                if let set = building.solved(next, start, flow), !set.isEmpty {
                    for function in set.sorted() { found.append(.function(function)) }
                    continue
                }
            default: break
            }
            found.append(.unknown(reason(next, flow)))
        }
        return found
    }

    private func reason(_ term: Int32, _ flow: SCFlow) -> SPReason {
        if Self.roots(term, flow).contains(where: { $0 == .arg(20) || $0 == .arg(22) }) { return .context }
        if case .stackArg = flow.terms[term] { return .stackArgument }
        let loaded = flow.terms.contains(term) {
            switch $0 {
            case .load, .word: true
            default: false
            }
        }
        if loaded { return .loaded }
        switch flow.terms[term] {
        case .returned: return .result
        case .address: return .address
        default: return .other
        }
    }

    /// §4, `from`, of a term that is no select.
    func from(_ term: Int32, _ flow: SCFlow) -> SPFrom {
        if !Self.isKnown(term, flow) { return SPFrom(kind: .unknown) }
        return switch flow.terms[term] {
        case .zero: SPFrom(kind: .null)
        case .object: SPFrom(kind: .new)
        case .load: SPFrom(kind: .loaded)
        case .word(let place, _): SPFrom(kind: flow.framedLoads.contains(place) ? .unknown : .loaded)
        case .arg(let register):
            register < 8 ? SPFrom(kind: .argument, register: register)
                : SPFrom(kind: register == 20 ? .ownContext : .unknown)
        case .stackArg: SPFrom(kind: .argument)
        default: SPFrom(kind: .unknown)
        }
    }

    private func select(_ term: Int32, _ flow: SCFlow) -> (flags: UInt64, condition: UInt8, Int32, Int32)? {
        guard Self.isKnown(term, flow), case .either(let flags, let condition, let first, let second) = flow.terms[term]
        else { return nil }
        return (flags, condition, first, second)
    }

    /// The contexts of a term: those of each arm of a select.
    func froms(_ term: Int32, _ flow: SCFlow) -> [SPFrom] {
        var found: [SPFrom] = []
        var waiting = [term]
        while let next = waiting.popLast() {
            if let arms = select(next, flow) {
                waiting.append(arms.3)
                waiting.append(arms.2)
            } else {
                found.append(from(next, flow))
            }
        }
        return found
    }

    /// §4, *One value, one context*: the values of `v`, each with the context that `x` gives with it.
    func pairs(_ v: Int32, marked: Bool, _ x: Int32, _ start: UInt64, _ flow: SCFlow) -> [SPPass] {
        var found: [SPPass] = []
        var waiting = [(v, x)]
        while let (value, context) = waiting.popLast() {
            let first = marked ? nil : select(value, flow), second = select(context, flow)
            if let first, let second {
                if first.flags == second.flags && first.condition == second.condition {
                    waiting.append((first.3, second.3))
                    waiting.append((first.2, second.2))
                } else {
                    for one in values(value, marked: marked, start, flow) {
                        found.append(SPPass(value: one, from: SPFrom(kind: .unpaired)))
                    }
                }
            } else if let first {
                waiting.append((first.3, context))
                waiting.append((first.2, context))
            } else if let second {
                waiting.append((value, second.3))
                waiting.append((value, second.2))
            } else {
                let one = from(context, flow)
                for passed in values(value, marked: marked, start, flow) {
                    found.append(SPPass(value: passed, from: one))
                }
            }
        }
        return found
    }
}
