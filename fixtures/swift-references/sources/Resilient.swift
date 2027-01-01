import ClassBase

// Classes whose superclass stands in a library built with library evolution: the runtime builds their
// metadata from a pattern.
public class Stored: Resilient {
    var count: Int = 2
    var name: String = "stored"
    public override func read() -> Int { count }
}

public class Plain: Resilient {
    public override func read() -> Int { 7 }
}

public class Grandchild: Stored {
    var more: Int8 = 1
}

public class Generic<Element>: Resilient {
    var item: Element
    var after: Int = 3
    public init(_ item: Element) {
        self.item = item
        super.init()
    }
    public override func read() -> Int { after }
}

public func use() -> Int { Stored().count + Stored().name.count + Grandchild().read() + Generic(1).read() }
