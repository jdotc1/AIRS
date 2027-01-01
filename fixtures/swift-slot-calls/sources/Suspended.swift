// Value witness calls behind a suspension: one part of an async function asks for the metadata, and a later part
// uses the witness table that the async context kept. Compiled and read as data, never run.
import Foundation

public final class Box: @unchecked Sendable {
    public var id: UUID
    public var place: URL
    public var day: Date
    public init(id: UUID, place: URL, day: Date) { self.id = id; self.place = place; self.day = day }
}

@inline(never) public func same(_ one: UUID?, _ other: UUID) -> Bool { one == other }
@inline(never) public func same(_ one: URL?, _ other: URL) -> Bool { one == other }
@inline(never) public func same(_ one: Date?, _ other: Date) -> Bool { one == other }
@inline(never) public func note(_ n: Int) -> Int { n &+ 1 }
@inline(never) public func pause() async { await Task.yield() }
@inline(never) public func answer(_ n: Int) async -> Int { await Task.yield(); return n }
@inline(never) public func change(_ value: inout UUID, _ other: UUID) async { await Task.yield(); value = other }
public struct Failed: Error { public init() {} }
@inline(never) public func check(_ n: Int) async throws { await Task.yield(); if n < 0 { throw Failed() } }

public func once(_ maybe: Box?, _ box: Box) async -> Bool {
    let kept = maybe?.id
    await pause()
    return same(kept, box.id)
}

public func twice(_ maybe: Box?, _ box: Box) async -> Bool {
    let kept = maybe?.place
    await pause()
    await pause()
    return same(kept, box.place)
}

public func looped(_ box: Box, _ count: Int) async -> Int {
    let start = box.day
    var total = 0
    for _ in 0..<count {
        await pause()
        if same(box.day, start) { total &+= 1 }
    }
    return total
}

// One way asks and stores again, the other keeps what the first part stored.
public func branched(_ box: Box, _ other: Box, _ n: Int) async -> Bool {
    var kept = box.id
    await pause()
    if n > 3 {
        kept = other.id
        await pause()
    }
    return same(kept, box.id)
}

public func both(_ maybe: Box?, _ box: Box) async -> Int {
    let first = maybe?.id
    let second = maybe?.place
    await pause()
    let one = same(first, box.id) ? 1 : 0
    return same(second, box.place) ? one &+ 2 : one
}

// A generic type of this module: its metadata comes from an accessor of this module.
public struct Pair<T: Equatable> {
    public var left: T
    public var right: T?
    public init(_ left: T, _ right: T?) { self.left = left; self.right = right }
}
@inline(never) public func equal<T>(_ one: Pair<T>, _ other: Pair<T>) -> Bool { one.left == other.left && one.right == other.right }
public final class Cell<T: Equatable>: @unchecked Sendable { public var value: T; public init(_ v: T) { value = v } }
public func paired<T: Equatable>(_ cell: Cell<T>, _ other: Cell<T>) async -> Bool {
    let kept = Pair(cell.value, other.value)
    await pause()
    return equal(kept, Pair(other.value, nil))
}

// The address of the value goes to a function that suspends and writes it.
public func handed(_ box: Box, _ other: Box) async -> Bool {
    var kept = box.id
    await change(&kept, other.id)
    return same(kept, box.id)
}

public func thrown(_ maybe: Box?, _ box: Box, _ n: Int) async throws -> Bool {
    let kept = maybe?.id
    try await check(n)
    return same(kept, box.id)
}

public func split(_ maybe: Box?, _ box: Box, _ n: Int) async -> Int {
    let kept = maybe?.day
    async let other = answer(n)
    let value = await other
    return same(kept, box.day) ? value : note(value)
}

public func continued(_ maybe: Box?, _ box: Box) async -> Bool {
    let kept = maybe?.place
    await withCheckedContinuation { (going: CheckedContinuation<Void, Never>) in going.resume() }
    return same(kept, box.place)
}
