// Declarations whose edits leave no trace in the metadata.

public struct Datum { public var value: Int = 1 }

public struct Span {
    var start: Int
    var end: Int
}

public struct Folio { var pages: Int }

public final class Tracker {
    var steps: Int = 0
    public func advance() { steps += 1 }
}

public final class Board { var cells: Int = 0 }

public struct Tally { var marks: Int }

public func total(_ values: [Int]) -> Int {
    var sum = 0
    for value in values { sum += value }
    return sum
}
