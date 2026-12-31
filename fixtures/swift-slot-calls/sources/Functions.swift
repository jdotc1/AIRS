// Calls of closures, function values and C function pointers: indirect, and through no slot.

public struct Failure: Error {}

public final class Holder {
    public var action: (Int) -> Int
    public init(_ action: @escaping (Int) -> Int) { self.action = action }
}
public struct Table {
    public var first: @convention(c) (Int32) -> Int32
    public var second: @convention(c) (Int32) -> Int32
}

@inline(never) public func apply(_ f: (Int) -> Int) -> Int {
    f(1)
}
@inline(never) public func applyStored(_ h: Holder) -> Int {
    h.action(2)
}
@inline(never) public func applyElement(_ all: [(Int) -> Int]) -> Int {
    all[0](3)
}
@inline(never) public func applyThrowing(_ f: (Int) throws -> Int) throws -> Int {
    try f(4)
}
@inline(never) public func applyAsync(_ f: (Int) async -> Int) async -> Int {
    await f(5)
}
@inline(never) public func applyC(_ f: @convention(c) (Int32) -> Int32) -> Int32 {
    f(6)
}
@inline(never) public func applyTable(_ t: UnsafePointer<Table>) -> Int32 {
    t.pointee.second(7)
}
