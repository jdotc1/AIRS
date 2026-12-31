// Calls through class vtables. One dynamic call to a source line.

open class Base {
    public var stored = 0
    public init() {}
    @inline(never) open func area() -> Int { stored &+ 1 }
    @inline(never) open func twice(_ x: Int) -> Int { x &* 2 }
    @inline(never) open func check(_ x: Int) throws -> Int { if x < 0 { throw Failure() }; return x }
    @inline(never) open func load(_ x: Int) async -> Int { x &+ stored }
    @inline(never) open func fetch(_ x: Int) async throws -> Int { if x < 0 { throw Failure() }; return x }
    @inline(never) open var size: Int {
        get { stored }
        set { stored = newValue }
    }
    @inline(never) open class func kind() -> Int { 1 }
}

public class Mid: Base {
    @inline(never) public override func area() -> Int { stored &+ 2 }
    @inline(never) public override func load(_ x: Int) async -> Int { x &+ 2 }
    @inline(never) public override func check(_ x: Int) throws -> Int { x &+ 2 }
    @inline(never) public override class func kind() -> Int { 2 }
}

public final class Leaf: Mid {
    @inline(never) public override func twice(_ x: Int) -> Int { x &* 3 }
    @inline(never) public override var size: Int {
        get { stored &+ 3 }
        set { stored = newValue &+ 3 }
    }
    @inline(never) public func own() -> Int { stored }
}

public struct Failure: Error {}

// A chain that only the module can extend.
class Inner {
    @inline(never) func step() -> Int { 1 }
}
class InnerMid: Inner {
    @inline(never) override func step() -> Int { 2 }
}
final class InnerLeaf: InnerMid {
    @inline(never) override func step() -> Int { 3 }
}

open class Box<Element> {
    public var item: Element
    public init(_ item: Element) { self.item = item }
    @inline(never) open func get() -> Element { item }
    @inline(never) open func put(_ value: Element) { item = value }
}
public final class IntBox: Box<Int> {
    @inline(never) public override func get() -> Int { item &+ 1 }
}

open class Widget {
    public let n: Int
    public required init(n: Int) { self.n = n }
    @inline(never) open class func make(_ n: Int) -> Widget { Widget(n: n) }
}
public class Gadget: Widget {
    public required init(n: Int) { super.init(n: n &+ 1) }
    @inline(never) public override class func make(_ n: Int) -> Widget { Gadget(n: n) }
}

@inline(never) public func callArea(_ b: Base) -> Int {
    b.area()
}
@inline(never) public func callTwice(_ b: Base) -> Int {
    b.twice(4)
}
@inline(never) public func callAreaOnMid(_ b: Mid) -> Int {
    b.area()
}
@inline(never) public func callTwiceOnLeaf(_ b: Leaf) -> Int {
    b.twice(5)
}
@inline(never) public func callCheck(_ b: Base) throws -> Int {
    try b.check(4)
}
@inline(never) public func callLoad(_ b: Base) async -> Int {
    await b.load(4)
}
@inline(never) public func callFetch(_ b: Base) async throws -> Int {
    try await b.fetch(4)
}
@inline(never) public func readSize(_ b: Base) -> Int {
    b.size
}
@inline(never) public func writeSize(_ b: Base) {
    b.size = 9
}
@inline(never) func increment(_ v: inout Int) { v &+= 1 }
@inline(never) public func modifySize(_ b: Base) {
    increment(&b.size)
}
@inline(never) public func callKind(_ t: Base.Type) -> Int {
    t.kind()
}
@inline(never) public func callKindOfValue(_ b: Base) -> Int {
    type(of: b).kind()
}
@inline(never) public func allocatedHere() -> Int {
    let b = Mid()
    return b.area()
}
@inline(never) public func allocatedAsBase() -> Int {
    let b: Base = Mid()
    return b.twice(6)
}
@inline(never) func callStep(_ i: Inner) -> Int {
    i.step()
}
@inline(never) func callStepOnMid(_ i: InnerMid) -> Int {
    i.step()
}
public func driveInner(_ n: Int) -> Int {
    let a: Inner = n == 0 ? Inner() : n == 1 ? InnerMid() : InnerLeaf()
    let b: InnerMid = n == 0 ? InnerMid() : InnerLeaf()
    return callStep(a) &+ callStepOnMid(b)
}
@inline(never) public func callGet(_ b: Box<Int>) -> Int {
    b.get()
}
@inline(never) public func callPut<T>(_ b: Box<T>, _ v: T) {
    b.put(v)
}
@inline(never) public func construct(_ t: Widget.Type) -> Widget {
    t.init(n: 3)
}
@inline(never) public func factory(_ t: Widget.Type) -> Widget {
    t.make(4)
}
