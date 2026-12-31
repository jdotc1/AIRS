/// The terms of `swift-slot-flow-v2` (contract §3), each known by its number so that a state holds numbers.
/// Number 0 is nothing known.

/// The type of a `metadata` or `object` term.
enum SCType: Hashable {
    /// The descriptor of a type of this image.
    case local(UInt64)
    /// The accessor's symbol of a type of another image.
    case symbol(String)
    case unnamed
}

enum SCTerm: Hashable {
    case unknown
    case page(UInt64)
    case address(UInt64)
    case stack(Int64)
    case arg(Int)
    case load(base: Int32, offset: Int64, at: UInt64)
    case plus(Int32, Int64)
    case blend(Int32, UInt64)
    case imported(String)
    case mask
    case isa(Int32, at: UInt64)
    case zero
    case half(Int32)
    case offset(Int32)
    case code(Int32)
    case metadata(SCType)
    case object(SCType)
    case witness

    var child: Int32? {
        switch self {
        case .load(let base, _, _): base
        case .plus(let term, _), .blend(let term, _), .isa(let term, _): term
        case .half(let term), .offset(let term), .code(let term): term
        default: nil
        }
    }
}

struct SCTerms {
    private(set) var values: [SCTerm] = [.unknown]
    private var depths: [Int] = [0]
    private var positions: [SCTerm: Int32] = [:]

    subscript(number: Int32) -> SCTerm { values[Int(number)] }

    /// A term of more than 8 steps is nothing known, and so is one that holds nothing known.
    mutating func number(_ term: SCTerm) -> Int32 {
        if term == .unknown || term.child == 0 { return 0 }
        if let known = positions[term] { return known }
        let depth = 1 + (term.child.map { depths[Int($0)] } ?? 0)
        if depth > 8 { return 0 }
        let number = Int32(values.count)
        values.append(term)
        depths.append(depth)
        positions[term] = number
        return number
    }
}
