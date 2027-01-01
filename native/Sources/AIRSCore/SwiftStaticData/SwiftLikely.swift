/// What a row states only under one assumption (static data contract §7.1 and slot calls contract §8.1): that no
/// function on the way of a call writes its caller's frame or replaces x19 to x28, except where its words say so
/// without a distance. The assumption is not checked, and nothing outside a `likely` rests on it.
public struct SwiftLikely: Equatable, Sendable {
    public static let assumption = "calleeKeepsFrame"

    /// The keys beside `assumption`.
    private let fields: [(key: String, value: SMJSON)]

    var json: SMJSON { .fields([("assumption", .string(Self.assumption))] + fields) }

    public static func == (left: SwiftLikely, right: SwiftLikely) -> Bool {
        written(left.json) == written(right.json)
    }

    /// A row that the document does not have.
    init(whole row: SMJSON) {
        if case .fields(let found) = row { fields = found } else { fields = [] }
    }

    /// What `given` states and `row`, which is unknown, does not, with the keys of `apart` as `given` has them; nil
    /// when both have another key with different values.
    init?(beside row: SMJSON, _ given: SMJSON, apart: Set<String>) {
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
        fields = kept
    }

    private static func written(_ value: SMJSON) -> [UInt8] {
        var output: [UInt8] = []
        value.write(into: &output)
        return output
    }
}
