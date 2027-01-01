public protocol Named {
    func name() -> String
}

public class Base: Named {
    var count = 0
    public init() {}
    public func name() -> String { "base" }
    public func bump() { count += 1 }
    public class func rank() -> Int { 0 }
}

public class Derived: Base {
    override public func name() -> String { "derived" }
    override public func bump() { count += 2 }
    override public class func rank() -> Int { 1 }
    public func extra() -> Int { count }
}

public struct Box<Item> {
    public var item: Item
}

public enum Choice {
    case number(Int)
    case nothing
}
