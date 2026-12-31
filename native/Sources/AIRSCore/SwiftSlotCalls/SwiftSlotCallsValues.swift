/// What the flow of `swift-slot-flow-v6` holds and what it says about each indirect branch.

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
        for lane in 0..<4 where kept[lane] != 0 && kept[lane] != other.kept[lane] {
            let joined = reloads.joined(kept[lane], other.kept[lane])
            if joined != kept[lane] { kept[lane] = joined; changed = true }
        }
        return changed
    }
}

/// A load of a value from the frame, with the stores that a path from which it can have the value ends with.
struct SCReload: Hashable {
    let slot: Int64
    let load: UInt64
    /// Ascending, each once.
    var stores: [UInt64]
    /// The reload that the value went through before this one, 0 for none.
    var before: Int32
}

/// The reloads, each known by its number from 1 so that a value holds numbers.
struct SCReloads {
    private var values: [SCReload] = []
    private var positions: [SCReload: Int32] = [:]

    subscript(number: Int32) -> SCReload { values[Int(number) - 1] }

    mutating func number(_ reload: SCReload) -> Int32 {
        if let known = positions[reload] { return known }
        values.append(reload)
        let number = Int32(values.count)
        positions[reload] = number
        return number
    }

    /// The reload of both paths, or 0 when they do not go through the same one.
    mutating func joined(_ first: Int32, _ second: Int32) -> Int32 {
        guard second != 0 else { return 0 }
        var result = self[first]
        let other = self[second]
        guard result.slot == other.slot, result.load == other.load else { return 0 }
        result.stores = Set(result.stores).union(other.stores).sorted()
        if result.before != other.before {
            result.before = result.before == 0 ? 0 : joined(result.before, other.before)
        }
        return number(result)
    }

    /// The chain from `number` without the reload of this slot by this word, so that a loop makes no chain
    /// without end.
    mutating func without(_ number: Int32, slot: Int64, load: UInt64) -> Int32 {
        guard number != 0 else { return 0 }
        var reload = self[number]
        if reload.slot == slot && reload.load == load { return reload.before }
        let before = without(reload.before, slot: slot, load: load)
        if before == reload.before { return number }
        reload.before = before
        return self.number(reload)
    }
}

/// Where a `metadata` or `witness` term came from: an address, or one call, by its place, of a function.
enum SCSource: Hashable {
    /// The bit of a place that says that the call is one of a callee that is walked through: such a call has no
    /// place in the function, so what it gave is never the same value as anything.
    static let walked: UInt64 = 1 << 63

    case address(UInt64)
    case symbol(String, at: UInt64)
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
    /// The table and anchor of its record, which state no computed jump (§3).
    let own: Set<UInt64>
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
    var pointerJump = false
    /// A `BR` form in a function that has released its frame there.
    var released = false
    /// The words of an async return (§3) but for what the term of the target says.
    var asyncReturn = false
    /// The function of the record of a direct async call.
    var direct: UInt64?
    /// `v` and x20 are siblings and x20 is set for this call (§5.4).
    var pair = false
    var pairName: String?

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
