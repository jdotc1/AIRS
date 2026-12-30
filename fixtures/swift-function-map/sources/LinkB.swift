// The module of the linked image that is built without library evolution.
// Compiled and inspected, never run.
import LinkA

public final class Derived: Base {
    override public func run() -> Int { 11 }
    override public func runLater() async -> Int { 12 }
    override public var level: Int {
        get { 13 }
        set {}
    }
}

open class Middle: Base {
    override open func rest() {}
    open func extra() -> Int { 14 }
}

public struct Simple: Plan {
    public init() {}
    public func one() -> Int { 21 }
    public static func six() -> Int { 22 }
}

public struct Full: Plan {
    public var four: Int = 0
    public init() {}
    public func one() -> Int { 23 }
    public func two() -> Int { 24 }
    public func three() async -> Int { 25 }
    public var five: Int {
        get async { 26 }
    }
    public static func six() -> Int { 27 }
    public func item() -> String? { nil }
}

public struct Generic<Element>: Plan {
    public var element: Element
    public func one() -> Int { 28 }
    public func two() -> Int { 29 }
    public static func six() -> Int { 30 }
}
