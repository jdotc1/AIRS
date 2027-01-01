/// What the flow of `swift-slot-flow-v14` holds and what it says about each indirect branch.

/// A register or stack slot: a term and what is carried beside it. Lane n of each of the three belongs to the
/// term n steps into it; a term has at most 8 steps. None of them is part of a term.
struct SCValue: Equatable {
    var term: Int32 = 0
    /// The marks of `AUT` words, 0 for none.
    var marks = SIMD8<Int32>()
    /// The reload from the frame that the value went through, 0 for none. Only the target, the table and the
    /// metadata of a value witness call are asked for (§5.3).
    var kept = SIMD4<Int32>()
    /// What a `metadata` or `witness` term came from, 0 for nothing known.
    var from = SIMD8<Int32>()

    /// `term`, built on this value.
    func under(_ term: Int32) -> SCValue {
        var result = SCValue(term: term)
        for lane in 1..<8 { result.marks[lane] = marks[lane - 1]; result.from[lane] = from[lane - 1] }
        for lane in 1..<4 { result.kept[lane] = kept[lane - 1] }
        return result
    }

    /// `term` in place of the outermost step of this value, as a word that gives a term leaves it.
    func replaced(_ term: Int32) -> SCValue {
        var result = self
        result.term = term
        result.marks[0] = 0
        result.kept[0] = 0
        result.from[0] = 0
        return result
    }

    /// Keeps what the other value, of the same term, has too. True when this value changed.
    mutating func meet(_ other: SCValue, _ reloads: inout SCReloads) -> Bool {
        var changed = false
        for lane in 0..<8 where marks[lane] != 0 && marks[lane] != other.marks[lane] {
            marks[lane] = 0
            changed = true
        }
        for lane in 0..<8 where from[lane] != 0 && from[lane] != other.from[lane] {
            from[lane] = 0
            changed = true
        }
        for lane in 0..<4 where other.kept[lane] != 0 && kept[lane] != other.kept[lane] {
            let joined = reloads.union(kept[lane], other.kept[lane])
            if joined != kept[lane] { kept[lane] = joined; changed = true }
        }
        return changed
    }
}

/// A load of a value from the frame, with one store that a path from which it can have the value ends with.
struct SCReload: Hashable {
    let slot: Int64
    let load: UInt64
    /// `SCReload.none` for a load of an argument that nothing stored.
    let store: UInt64

    static let none = UInt64.max
}

/// The sets of reloads, each known by its number from 1 so that a value holds numbers. A value has the reloads
/// that it went through on any path.
struct SCReloads {
    private var items: [SCReload] = []
    private var itemNumbers: [SCReload: Int32] = [:]
    /// The members of each set, by their numbers, ascending.
    private var sets: [[Int32]] = []
    private var setNumbers: [[Int32]: Int32] = [:]
    private var unions: [SIMD2<Int32>: Int32] = [:]
    /// The members that were read to make sets since `taken` was last asked.
    private var read = 0

    /// The reloads of the set, in no order.
    func members(_ number: Int32) -> [SCReload] {
        number == 0 ? [] : sets[Int(number) - 1].map { items[Int($0)] }
    }

    mutating func taken() -> Int {
        let result = read
        read = 0
        return result
    }

    private mutating func set(_ members: [Int32]) -> Int32 {
        if let known = setNumbers[members] { return known }
        sets.append(members)
        let number = Int32(sets.count)
        setNumbers[members] = number
        return number
    }

    /// The reloads of both.
    mutating func union(_ first: Int32, _ second: Int32) -> Int32 {
        if first == second || second == 0 { return first }
        if first == 0 { return second }
        let key = SIMD2(min(first, second), max(first, second))
        if let known = unions[key] { return known }
        let a = sets[Int(first) - 1], b = sets[Int(second) - 1]
        var merged: [Int32] = []
        merged.reserveCapacity(a.count + b.count)
        var i = 0, j = 0
        while i < a.count || j < b.count {
            if j >= b.count || (i < a.count && a[i] < b[j]) {
                merged.append(a[i])
                i += 1
            } else {
                if i < a.count && a[i] == b[j] { i += 1 }
                merged.append(b[j])
                j += 1
            }
        }
        read += merged.count
        let number = set(merged)
        unions[key] = number
        return number
    }

    /// The set with the load of `slot` at `load`, with each store that it can have the value from.
    mutating func adding(_ number: Int32, slot: Int64, load: UInt64, stores: [UInt64]) -> Int32 {
        var added: [Int32] = []
        for store in stores.isEmpty ? [SCReload.none] : stores {
            let item = SCReload(slot: slot, load: load, store: store)
            if let known = itemNumbers[item] {
                added.append(known)
            } else {
                itemNumbers[item] = Int32(items.count)
                added.append(Int32(items.count))
                items.append(item)
            }
        }
        added.sort()
        read += added.count
        return union(number, set(added))
    }
}

/// Where a `metadata` or `witness` term came from: an address, or one call, by its place, of a function. The
/// place of a call in a callee that is walked through is a number for the call word together with the `BL`s that
/// lead to it, with the highest bit set.
enum SCSource: Hashable {
    case address(UInt64)
    case symbol(SMBytes, at: UInt64)
    case function(UInt64, at: UInt64)
}

struct SCMark: Hashable {
    /// 0 IA, 1 IB, 2 DA, 3 DB.
    let key: UInt8
    let modifier: Int32
}

/// What the cases of a plain `BR` are listed by: the table of a table jump, or for an open switch all that
/// its cases in one function follow from.
enum SCCaseKey: Hashable {
    case table(UInt64)
    case open(table: UInt64, anchor: UInt64, width: Int, shift: Int, signed: Bool)
}

/// A plain `BR` that a proven jump table of the static data document names.
struct SCTableJump {
    let table: UInt64
    /// The addresses that the cases lead to, ascending and each once; made once for each record and shared
    /// by its branches, as are their texts.
    let targets: [UInt64]
    let text: [String]
}

/// An address that the image states, and the words of the code that alone state it: none for a pointer slot.
struct SCStated {
    let address: UInt64
    let words: [UInt64]
}

/// A direct branch to a function whose callers can say what it is passed (§5.2), with the terms of x0 to x7
/// and x20 in front of it; 0 is nothing known, and so is a term with a mark.
struct SCCall {
    static let registers = [0, 1, 2, 3, 4, 5, 6, 7, 20]
    /// The address of the branch.
    let at: UInt64
    let target: UInt64
    let terms: [Int32]
}

/// One indirect branch of a function with what the flow knew in front of it.
struct SCSite {
    let address: UInt64
    let form: String
    var target = SCValue()
    /// The term of the modifier register; nil when the branch names none.
    var modifier: Int32?
    /// x1 to x3, where the last argument of a value witness is (§4, `indicated`, and §5.3).
    var last: [SCValue] = []
    var x0: Int32 = 0
    var x20: Int32 = 0
    /// Whether x20 holds a term that has a mark or is built on one.
    var x20Marked = false
    var x21: Int32 = 0
    var errorTested = false
    /// A jump whose target was loaded as a whole (§3).
    var pointerLoad: UInt64?
    /// A `BR` form in a function that has released its frame there.
    var released = false
    /// A `BR` form where the stack pointer holds what it held at the start, and whether its function is async.
    var stackAtStart = false
    var inAsync = false
    /// The words of an async return (§3) but for what the term of the target says.
    var asyncReturn = false
    /// §8.2: what a branch that authenticates checks its target against.
    var signed: SCSignature?
    /// The function of the record of a direct async call.
    var direct: UInt64?
    /// `v` and x20 are siblings and x20 is set for this call (§5.4).
    var pair = false
    var pairName: String?
    /// A loaded pair whose x20 is not set for this call.
    var contextAlsoRead = false

    var isJump: Bool { form.hasPrefix("br") }

    /// The `form` of an indirect branch word, or nil.
    static func form(_ word: UInt32) -> String? {
        switch word & 0xffff_fc00 {
        case 0xd73f_0800: return "blraa"
        case 0xd73f_0c00: return "blrab"
        case 0xd71f_0800: return "braa"
        case 0xd71f_0c00: return "brab"
        default: break
        }
        switch word & 0xffff_fc1f {
        case 0xd63f_0000: return "blr"
        case 0xd61f_0000: return "br"
        case 0xd63f_081f: return "blraaz"
        case 0xd63f_0c1f: return "blrabz"
        case 0xd61f_081f: return "braaz"
        case 0xd61f_0c1f: return "brabz"
        default: return nil
        }
    }
}
