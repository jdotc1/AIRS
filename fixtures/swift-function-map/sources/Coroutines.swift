// Callee-allocated coroutines, built with library evolution.
// Compiled and inspected, never run.
open class Store {
    private var raw = 0
    open var kept = 0

    public init() {}

    open var value: Int {
        yielding borrow { yield raw }
        yielding mutate { yield &raw }
    }
    open subscript(index: Int) -> Int {
        yielding borrow { yield raw + index }
        yielding mutate { yield &raw }
    }
    open func plain() -> Int { raw }
}

open class Shelf: Store {
    private var other = 0

    public override init() { super.init() }

    override open var value: Int {
        yielding borrow { yield other }
        yielding mutate { yield &other }
    }
    override open subscript(index: Int) -> Int {
        yielding borrow { yield other + index }
        yielding mutate { yield &other }
    }
    open var depth: Int {
        yielding borrow { yield other }
        yielding mutate { yield &other }
    }
}

public protocol Keeping {
    var first: Int { yielding borrow set }
    var second: Int { yielding borrow set }
    var third: Int { get set }
    subscript(index: Int) -> Int { yielding borrow set }
    func plain() -> Int
}

extension Keeping {
    public var second: Int {
        yielding borrow { yield 2 }
        set {}
    }
    public var third: Int {
        get { 3 }
        set {}
    }
    public subscript(index: Int) -> Int {
        yielding borrow { yield index }
        yielding mutate {
            var local = index
            yield &local
        }
    }
    public func plain() -> Int { 4 }
}

public struct Drawer: Keeping {
    var held = 0
    public init() {}
    public var first: Int {
        yielding borrow { yield held }
        yielding mutate { yield &held }
    }
}
