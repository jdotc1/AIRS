/// The terms of `swift-slot-flow-v12` (contract §3), each known by its number so that a state holds numbers.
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
    case load(base: Int32, offset: Int64, at: UInt64)
    case plus(Int32, Int64)
    case blend(Int32, UInt64)
    /// What the `BL` at `at` left in x`index`.
    case returned(at: UInt64, index: Int)
    /// The first term when `condition` holds for the flags of the word at `flags`, else the second.
    case either(flags: UInt64, condition: UInt8, Int32, Int32)
    case imported(SMBytes)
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

    /// Whether no other term than a `blend` can be built on this one.
    var isLeafOnly: Bool {
        switch self {
        case .block, .constant, .aligned, .frame: true
        default: false
        }
    }

    var child: Int32? {
        switch self {
        case .load(let base, _, _): base
        case .plus(let term, _), .blend(let term, _), .isa(let term, _): term
        case .half(let term), .offset(let term), .code(let term), .aligned(let term): term
        default: nil
        }
    }
}

struct SCTerms {
    private(set) var values: [SCTerm] = [.unknown]
    private var depths: [Int] = [0]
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

    /// A term of more than 8 steps is nothing known, and so is one that holds nothing known.
    mutating func number(_ term: SCTerm) -> Int32 {
        if term == .unknown || term.child == 0 { return 0 }
        if case .blend = term {} else if let child = term.child, values[Int(child)].isLeafOnly { return 0 }
        if let known = positions[term] { return known }
        var depth = 1 + (term.child.map { depths[Int($0)] } ?? 0)
        if case .either(_, _, let first, let second) = term {
            if first == 0 || second == 0 { return 0 }
            depth = 1 + max(depths[Int(first)], depths[Int(second)])
        }
        if depth > 8 { return 0 }
        let number = Int32(values.count)
        values.append(term)
        depths.append(depth)
        positions[term] = number
        return number
    }
}
