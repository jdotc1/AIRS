// Value witnesses of one named type that two paths load, each at its own place, and that one call behind them uses.
import Foundation

public final class Box {
    public let id: UUID
    public let place: URL
    public let day: Date
    public init(id: UUID, place: URL, day: Date) { self.id = id; self.place = place; self.day = day }
}

@inline(never) public func same(_ one: UUID?, _ other: UUID) -> Bool { one == other }
@inline(never) public func same(_ one: URL?, _ other: URL) -> Bool { one == other }
@inline(never) public func same(_ one: Date?, _ other: Date) -> Bool { one == other }
@inline(never) public func both(_ one: UUID?, _ other: UUID?) -> Bool { one == other }
@inline(never) public func note(_ n: Int) -> Int { n &+ 1 }

// One path copies and marks the optional as full, the other marks it as empty; then a second copy follows.
public func identifiers(_ maybe: Box?, _ box: Box) -> Bool { same(maybe?.id, box.id) }
public func places(_ maybe: Box?, _ box: Box) -> Bool { same(maybe?.place, box.place) }
public func days(_ maybe: Box?, _ box: Box) -> Bool { same(maybe?.day, box.day) }
public func optionals(_ maybe: Box?, _ other: Box?) -> Bool { both(maybe?.id, other?.id) }

// Each path destroys a value of its own, and one more is destroyed behind them.
public func destroys(_ box: Box, _ other: Box, _ n: Int) -> Int {
    let kept = box.id
    var total = n
    if n > 3 {
        let first = other.id
        total = same(first, kept) ? note(n) : n
    } else {
        let second = box.id
        total = same(second, kept) ? n : note(note(n))
    }
    return same(kept, other.id) ? total : note(total)
}

// Two types at one place where paths meet: their witnesses are two values.
public func different(_ box: Box, _ n: Int) -> Int {
    if n > 3 { let u = box.id; return same(u, box.id) ? 1 : note(n) }
    let u = box.place; return same(u, box.place) ? 2 : note(n)
}

// A generic type: one accessor, and each call of it can give another type.
@inline(never) public func holds<T: Equatable>(_ one: T?, _ other: T) -> Bool { one == other }
public final class Cell<T: Equatable> { public let value: T; public init(_ v: T) { value = v } }
public func cells<T: Equatable>(_ maybe: Cell<T>?, _ cell: Cell<T>) -> Bool { holds(maybe?.value, cell.value) }
public func wrapped(_ maybe: Cell<UUID?>?, _ cell: Cell<UUID?>) -> Bool { holds(maybe?.value, cell.value) }

// What two paths loaded is used again and again behind them: in a loop, no path into the call has it by itself.
public func repeated(_ maybe: Box?, _ all: [Box]) -> Int {
    var total = same(maybe?.id, all[0].id) ? 1 : 0
    for box in all where same(box.id, box.id) { total &+= 1 }
    return total
}
public func latest(_ days: [Date], _ box: Box, _ all: [Box]) -> Int {
    let start = days.first ?? box.day
    var total = 0
    for other in all { let day = other.day; if same(day, start) { total &+= note(total) } }
    return total
}
public func chosen(_ ids: [UUID], _ more: [UUID], _ box: Box, _ all: [Box]) -> Int {
    let one = ids.first ?? box.id
    var total = 0
    for other in all { if same(other.id, one) { total &+= 1 } else if same(more.last ?? other.id, one) { total &+= 2 } }
    return total
}
