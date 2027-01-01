/// The terms of `swift-slot-flow-v14` (contract §3), each known by its number so that a state holds numbers.
/// Number 0 is nothing known.

/// The type of a `metadata` or `object` term.
enum SCType: Hashable {
    /// The descriptor of a type of this image.
    case local(UInt64)
    /// The accessor's symbol of a type of another image.
    case symbol(SMBytes)
    case unnamed
}

enum SCTerm: Hashable {
    case unknown
    case page(UInt64)
    case address(UInt64)
    case stack(Int64)
    case arg(Int)
    /// What the eight bytes at `d` above the stack pointer held at the entry: an argument on the stack.
    case stackArg(Int64)
    /// What the load at `at` gave its register number `index`, when nothing else is known of it.
    case word(at: UInt64, index: Int)
    /// A load at `at`. `set` is 0, or for a joined load (§3) the number of all its addresses, of which `at` is
    /// the lowest.
    case load(base: Int32, set: Int32, offset: Int64, at: UInt64)
    case plus(Int32, Int64)
    case blend(Int32, UInt64)
    /// What the `BL` at `at` left in x`index`.
    case returned(at: UInt64, index: Int)
    /// The first term when `condition` holds for the flags of the word at `flags`, else the second.
    case either(flags: UInt64, condition: UInt8, Int32, Int32)
    case imported(SMBytes)
    /// The function that ends the access which the coroutine accessor of another image began.
    case resume(SMBytes)
    case mask
    case isa(Int32, at: UInt64)
    case zero
    case half(Int32)
    case offset(Int32)
    case code(Int32)
    case metadata(SCType)
    case object(SCType)
    case witness
    /// A stack block whose size is known only at run time.
    case block
    /// Two terms that the table of §3 does not list and that are nothing known to every rule but those that
    /// name them: a constant, and the word at 64 of a table rounded up to a multiple of 16.
    case constant(UInt64)
    case aligned(Int32)
    /// An address of the frame without its number (D §4.2): nothing known to every rule that asks for a value.
    case frame
    /// §8.1, `contextKeepsTables`: an address of the function's async context, with its number or without, and in a
    /// return part the context of the function that was called.
    case context(Int64)
    case inContext
    case calledContext
    /// On arm64e, the context of the called function's parent as it is loaded: nothing known, until an `AUT`.
    case signedContext

    /// Whether no other term than a `blend` can be built on this one.
    var isLeafOnly: Bool {
        switch self {
        case .block, .constant, .aligned, .frame, .context, .inContext, .calledContext, .signedContext: true
        // §3: only the row of §4 says anything of `resume(s)`: a load or a sum on it is nothing known.
        case .resume: true
        default: false
        }
    }

    var child: Int32? {
        switch self {
        case .load(let base, _, _, _): base
        case .plus(let term, _), .blend(let term, _), .isa(let term, _): term
        case .half(let term), .offset(let term), .code(let term), .aligned(let term): term
        default: nil
        }
    }
}

struct SCTerms {
    private(set) var values: [SCTerm] = [.unknown]
    private var depths: [Int] = [0]
    /// Whether the term is joined (§3): it has a load with several addresses, at any depth.
    private var joins: [Bool] = [false]
    /// The addresses of the joined loads, ascending, each set known by its number from 1.
    private(set) var addressSets: [[UInt64]] = [[]]
    private var setNumbers: [[UInt64]: Int32] = [:]
    private var positions: [SCTerm: Int32] = [:]

    /// The arguments on the stack, d = 0, 8, … 504; their numbers follow each other from 1.
    static let stackArguments = 64
    /// The offsets of the function witnesses in a value witness table (S §5).
    static let witnesses: Set<Int64> = [0x00, 0x08, 0x10, 0x18, 0x20, 0x28, 0x30, 0x38, 0x58, 0x60, 0x68]

    init() {
        for index in 0..<Self.stackArguments { _ = number(.stackArg(Int64(index * 8))) }
        _ = number(.frame)
    }

    /// The number of `frame`, which follows those of the arguments on the stack.
    static let frame = Int32(stackArguments + 1)

    static func stackArgument(_ index: Int) -> Int32 { Int32(index + 1) }

    subscript(number: Int32) -> SCTerm { values[Int(number)] }

    /// Whether the term has a number.
    func has(_ term: SCTerm) -> Bool { positions[term] != nil }

    /// Whether `test` holds for the term or for one that it is built on.
    func contains(_ term: Int32, _ test: (SCTerm) -> Bool) -> Bool {
        var current = term
        while current != 0 {
            let value = values[Int(current)]
            if test(value) { return true }
            if case .either(_, _, let first, let second) = value {
                return contains(first, test) || contains(second, test)
            }
            current = value.child ?? 0
        }
        return false
    }

    /// Whether `term` is a word or is built on one.
    func hasWord(_ term: Int32) -> Bool {
        contains(term) { if case .word = $0 { true } else { false } }
    }

    /// A term of more than 8 steps is nothing known, and so is one that holds nothing known, and one that would
    /// be computed from a joined term (§3), but for the word of a joined table.
    mutating func number(_ term: SCTerm) -> Int32 {
        if term == .unknown || term.child == 0 { return 0 }
        if case .blend = term {} else if let child = term.child, values[Int(child)].isLeafOnly { return 0 }
        if let child = term.child, joins[Int(child)] {
            guard case .load = term, isTableOfMetadata(child) else { return 0 }
        }
        if case .either(_, _, let first, let second) = term, joins[Int(first)] || joins[Int(second)] { return 0 }
        if let known = positions[term] { return known }
        var depth = 1 + (term.child.map { depths[Int($0)] } ?? 0)
        if case .either(_, _, let first, let second) = term {
            if first == 0 || second == 0 { return 0 }
            depth = 1 + max(depths[Int(first)], depths[Int(second)])
        }
        if depth > 8 { return 0 }
        let number = Int32(values.count)
        var joined = term.child.map { joins[Int($0)] } ?? false
        if case .load(_, let set, _, _) = term, set != 0 { joined = true }
        values.append(term)
        depths.append(depth)
        joins.append(joined)
        positions[term] = number
        return number
    }

    /// Whether the term is joined (§3): every rule but those that the contract names takes it for nothing known.
    func isJoined(_ term: Int32) -> Bool { joins[Int(term)] }

    /// Whether `address` is one of the addresses of a load with this `set` and this lowest address.
    static func stands(_ address: UInt64, _ set: Int32, _ at: UInt64, _ sets: [[UInt64]]) -> Bool {
        set == 0 ? at == address : sets[Int(set)].contains(address)
    }

    /// The addresses of a load with this `set` and this lowest address, ascending.
    func addresses(_ set: Int32, _ at: UInt64) -> [UInt64] { set == 0 ? [at] : addressSets[Int(set)] }

    /// Whether a `PAC`, `AUT` or `XPAC` word leaves this term: not one that nothing is built on, and not a
    /// joined one (§3).
    func canBeSigned(_ term: Int32) -> Bool {
        // §3: these words leave the term of Xd, and `resume(s)` is no sum or load for them.
        if case .resume = self[term] { return true }
        return term != 0 && !self[term].isLeafOnly && !isJoined(term)
    }

    /// More addresses than this make a load nothing known.
    static let joinedAddresses = 8

    /// §3, joined loads: the term of two that are equal but for the addresses of their loads, each load with the
    /// addresses of both; 0 when they are not joined.
    mutating func join(_ first: Int32, _ second: Int32) -> Int32 {
        if first == second { return first }
        guard case .load(let base, let set, let offset, let at) = values[Int(first)],
              case .load(let otherBase, let otherSet, let otherOffset, let otherAt) = values[Int(second)],
              offset == otherOffset else { return 0 }
        var under = base
        if case .metadata = values[Int(base)] {
            // `load(metadata(T), -8, p)`.
            guard offset == -8, base == otherBase else { return 0 }
        } else {
            // `load(load(metadata(T), -8, q), o, p)`.
            guard isTableOfMetadata(base), isTableOfMetadata(otherBase) else { return 0 }
            under = join(base, otherBase)
            if under == 0 { return 0 }
        }
        let all = Set(addresses(set, at)).union(addresses(otherSet, otherAt)).sorted()
        if all.count > Self.joinedAddresses { return 0 }
        var number: Int32 = 0
        if all.count > 1 {
            if let known = setNumbers[all] {
                number = known
            } else {
                number = Int32(addressSets.count)
                addressSets.append(all)
                setNumbers[all] = number
            }
        }
        return self.number(.load(base: under, set: number, offset: offset, at: all[0]))
    }

    private func isTableOfMetadata(_ term: Int32) -> Bool {
        guard case .load(let metadata, _, -8, _) = values[Int(term)] else { return false }
        if case .metadata = values[Int(metadata)] { return true }
        return false
    }
}
