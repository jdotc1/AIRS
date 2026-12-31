/// What the flow of `swift-slot-flow-v3` holds and what it says about each indirect branch.

/// A register or stack slot: a term and the marks of `AUT` words, 0 for none. Lane n is the mark of the term
/// n steps into it; a term has at most 8 steps. Marks are no part of a term.
struct SCValue: Equatable {
    var term: Int32 = 0
    var marks = SIMD8<Int32>()

    /// The marks of a term that is built on one with these marks.
    var over: SIMD8<Int32> {
        var result = SIMD8<Int32>()
        for lane in 1..<8 { result[lane] = marks[lane - 1] }
        return result
    }

    /// The marks without that of the outermost step, as a word that gives a term leaves them.
    var unmarked: SIMD8<Int32> {
        var result = marks
        result[0] = 0
        return result
    }

    /// Drops every mark that the other value does not have. True when one was dropped.
    mutating func keep(marksOf other: SCValue) -> Bool {
        var changed = false
        for lane in 0..<8 where marks[lane] != 0 && marks[lane] != other.marks[lane] {
            marks[lane] = 0
            changed = true
        }
        return changed
    }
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
    /// The terms of x1 to x3, where the last argument of a value witness is (§4, `indicated`).
    var last = SIMD3<Int32>()
    var x20: Int32 = 0
    var x21: Int32 = 0
    var errorTested = false
    /// A jump whose target was loaded as a whole (§3).
    var pointerJump = false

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
