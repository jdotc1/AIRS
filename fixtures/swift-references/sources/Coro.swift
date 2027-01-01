import CoroBase

// Overrides for the override table, and witnesses for the resilient witness table.
public final class Child: Base {
    public override var v: [Int] {
        yielding borrow { yield storage }
        yielding mutate { yield &storage }
    }
    public override func wait() async {}
}
public struct Kept: Held {
    var storage = [1]
    public var v: [Int] {
        yielding borrow { yield storage }
        yielding mutate { yield &storage }
    }
}

// Callers, so that code refers to the pointers.
public func read(_ child: Child, _ kept: Kept, _ held: any Held) -> Int {
    child.v.count + kept.v.count + held.v.count
}
public func change(_ child: Child, _ held: inout any Held) {
    child.v.append(1)
    held.v.append(1)
}
public func readLater(_ child: Child, _ held: any Held) async -> Int {
    await child.wait()
    return child.v.count + held.v.count + (await held.later())
}

// A base in this image, so that the method descriptors of the override table stand here too.
open class Near {
    public var storage = [1]
    public init() {}
    open var v: [Int] {
        yielding borrow { yield storage }
        yielding mutate { yield &storage }
    }
    open func wait() async {}
}
public final class Under: Near {
    public override var v: [Int] {
        yielding borrow { yield [2] }
        yielding mutate { yield &storage }
    }
    public override func wait() async {}
}
