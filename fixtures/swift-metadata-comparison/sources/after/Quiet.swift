// Declarations whose edits leave no trace in the metadata.

public struct Datum { public var value: Int = 2 }  // another default value

public struct Span {
    var start: Int
    var end: Int
    var length: Int { end - start }  // a computed property
    func shifted(by offset: Int) -> Span { Span(start: start + offset, end: end + offset) }  // a method
}

struct Folio { var pages: Int }  // was public

public final class Tracker {
    var steps: Int = 0
    public func advance() { steps += 2 }  // another body
}

@MainActor public final class Board { var cells: Int = 0 }  // isolated to the main actor

public struct Tally {
    var marks: Int
    static let limit = 10  // a static property
}

public func total(_ values: [Int]) -> Int {
    var sum = 0
    var seen = 0  // another local
    for value in values {
        sum += value
        seen += 1
    }
    return seen == 0 ? 0 : sum
}
