/// What a row states only under one assumption (static data contract §7.1 and slot calls contract §8.1): that no
/// function on the way of a call writes its caller's frame or replaces x19 to x28, except where its words say so
/// without a distance. The assumption is not checked, and nothing outside a `likely` rests on it.
public struct SwiftLikely: Equatable, Sendable {
    public static let assumption = "calleeKeepsFrame"
    /// The other assumption that a slot call can name.
    public static let tailAssumption = "brIsTailCall"
    /// The third, which contains the first: a call also leaves the spilled tables of the frame.
    public static let spillAssumption = "calleeKeepsSpills"
    /// The fourth, which contains the third: nor does a store through an address that is not known to be of the
    /// frame write a spilled table.
    public static let storeAssumption = "storesKeepSpills"
    /// The fifth, which contains none and is contained in none: nothing but the parts of an async function changes
    /// the tables that they keep in its context.
    public static let contextAssumption = "contextKeepsTables"

    /// The assumption under which the keys stand.
    public let by: String
    /// The keys beside `assumption`.
    private var fields: [(key: String, value: SMJSON)]

    var json: SMJSON { .fields([("assumption", .string(by))] + fields) }

    public static func == (left: SwiftLikely, right: SwiftLikely) -> Bool {
        written(left.json) == written(right.json)
    }

    /// A row that the document does not have.
    init(whole row: SMJSON) {
        by = Self.assumption
        if case .fields(let found) = row { fields = found } else { fields = [] }
    }

    /// What `given` states and `row`, which is unknown, does not, with the keys of `apart` as `given` has them; nil
    /// when both have another key with different values.
    init?(beside row: SMJSON, _ given: SMJSON, apart: Set<String>, assumption: String = SwiftLikely.assumption) {
        guard case .fields(let old) = row, case .fields(let new) = given else { return nil }
        let held = Dictionary(old.map { ($0.key, $0.value) }) { first, _ in first }
        var kept: [(key: String, value: SMJSON)] = []
        for field in new {
            if !apart.contains(field.key), let value = held[field.key] {
                if Self.written(value) != Self.written(field.value) { return nil }
                continue
            }
            kept.append(field)
        }
        by = assumption
        fields = kept
    }

    /// Slot calls contract §8.1: what an `otherEntry` row would say when the `BR`s at `at` leave the function; nil
    /// when it then states nothing of the call.
    init?(tailCall given: SMJSON, at: [UInt64]) {
        guard case .fields(let all) = given else { return nil }
        let kept = all.filter { !["address", "function", "form"].contains($0.key) }
        let stated = kept.contains { $0.key == "state" && Self.written($0.value) != Self.written(.string("unknown")) }
        if !stated && kept.allSatisfy({ ["state", "reason", "refusal", "conventionReason"].contains($0.key) }) {
            return nil
        }
        by = Self.tailAssumption
        fields = kept + [("at", .list(at) { .string("0x" + String($0, radix: 16)) })]
    }

    /// With one more key, which no row has.
    mutating func add(_ key: String, _ value: SMJSON) { fields.append((key, value)) }

    private static func written(_ value: SMJSON) -> [UInt8] {
        var output: [UInt8] = []
        value.write(into: &output)
        return output
    }
}
