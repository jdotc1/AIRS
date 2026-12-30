// Overrides and conformances of callee-allocated coroutines of an imported module.
// Compiled and inspected, never run.
import Coroutines

open class Cabinet: Store {
    private var own = 0

    public override init() { super.init() }

    override open var value: Int {
        yielding borrow { yield own }
        yielding mutate { yield &own }
    }
    override open subscript(index: Int) -> Int {
        yielding borrow { yield own + index }
        yielding mutate { yield &own }
    }
    override open var kept: Int {
        get { own }
        set { own = newValue }
    }
    open var width: Int {
        yielding borrow { yield own }
        yielding mutate { yield &own }
    }
}

public struct Chest: Keeping {
    var held = 0
    public init() {}
    public var first: Int {
        yielding borrow { yield held }
        yielding mutate { yield &held }
    }
    public var second: Int {
        yielding borrow { yield held }
        set { held = newValue }
    }
    public var third: Int {
        get { held }
        set { held = newValue }
    }
    public subscript(index: Int) -> Int {
        yielding borrow { yield held + index }
        yielding mutate { yield &held }
    }
    public func plain() -> Int { held }
}

public struct Tray: Keeping {
    public var first: Int = 0
    public init() {}
}

// A protocol of this module, with a callee-allocated requirement.
public protocol Sorting {
    var order: Int { yielding borrow set }
}

public struct Rack: Sorting {
    public var order: Int = 0
    public init() {}
}
