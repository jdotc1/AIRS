import Foundation

public final class Box { public var count = 0; public init() {} }

nonisolated(unsafe) private var sink = 0

@inline(never) public func record(_ value: Int) { sink &+= value }

open class Shape {
    open var sides: Int
    open var label: String { didSet { record(label.count) } }
    public required init(sides: Int) { self.sides = sides; self.label = "shape" }
    open func area() -> Double { Double(sides) }
    open func describe() -> String { "shape \(sides)" }
    open func validate() throws -> Bool { if sides < 0 { throw CancellationError() }; return true }
    open func refresh() async -> Int { sides }
    open func load() async throws -> Int { sides &+ 1 }
    public final func identity() -> Int { sides &* 31 }
    open class func family() -> String { "shape" }
    internal func unusedHelper() { record(91) }
    open func twinFirst() -> Int { sides &+ 7777 }
    open func twinSecond() -> Int { sides &+ 7777 }
}

open class Polygon: Shape {
    public required init(sides: Int) { super.init(sides: sides) }
    open override func area() -> Double { Double(sides) * 2 }
    open override func describe() -> String { "polygon " + super.describe() }
    open override var sides: Int { get { super.sides } set { super.sides = newValue } }
    open func perimeter() -> Double { Double(sides) * 3 }
    open func scale(by factor: Int) { sides &*= factor }
}

open class Square: Polygon {
    public required init(sides: Int) { super.init(sides: sides) }
    public final override func area() -> Double { 16 }
    open override func refresh() async -> Int { 4 }
    open override func load() async throws -> Int { 44 }
    open override func validate() throws -> Bool { true }
    open override class func family() -> String { "square" }
    open var diagonal: Double = 1.5
}

class Hidden {
    func ping() -> Int { 1 }
    func pong() -> Int { 2 }
    func never() -> Int { 3 }
}
final class HiddenChild: Hidden {
    override func ping() -> Int { 11 }
}

open class Managed: NSObject {
    open var tag2 = 0
    open func bump() { tag2 &+= 1 }
    open override var description: String { "managed \(tag2)" }
}

open class Stack<Element> {
    open var items: [Element] = []
    public init() {}
    open func push(_ item: Element) { items.append(item) }
    open func pop() -> Element? { items.popLast() }
    open func count() -> Int { items.count }
}

open class IntStack: Stack<Int> {
    public override init() { super.init() }
    open override func push(_ item: Int) { super.push(item &+ 1) }
    open func total() -> Int { items.reduce(0, &+) }
}

public struct Outer<Value> {
    open class Node {
        open var value: Value
        public init(value: Value) { self.value = value }
        open func visit() -> Value { value }
    }
}

open class Dated {
    open var when: Date
    open var link: URL?
    public init(when: Date) { self.when = when }
    open func age(_ now: Date) -> Double { now.timeIntervalSince(when) }
}

@inline(never) public func useShape(_ shape: Shape) async throws -> Int {
    record(Int(shape.area()) &+ shape.describe().count &+ shape.identity() &+ Shape.family().count)
    record(try shape.validate() ? shape.twinFirst() : shape.twinSecond())
    shape.label += "x"
    shape.sides &+= 1
    let a = await shape.refresh()
    let b = try await shape.load()
    return a &+ b &+ type(of: shape).family().count
}

@inline(never) public func makeShape(_ type: Shape.Type, _ n: Int) -> Shape { type.init(sides: n) }

public func shapes(_ n: Int) -> [Shape] {
    let hidden: [Hidden] = [Hidden(), HiddenChild()]
    for h in hidden { record(h.ping() &+ h.pong()) }
    return [makeShape(Shape.self, n), makeShape(Polygon.self, n), makeShape(Square.self, n)]
}

@inline(never) public func useStack<T>(_ stack: Stack<T>, _ item: T) -> Int {
    stack.push(item); _ = stack.pop(); return stack.count()
}

public func others(_ date: Date) -> Int {
    let managed = Managed(); managed.bump()
    let node = Outer<String>.Node(value: "n")
    let dated = Dated(when: date)
    record(node.visit().count &+ Int(dated.age(date)) &+ managed.description.count)
    let ints = IntStack(); record(ints.total())
    return useStack(ints, 3) &+ useStack(Stack<String>(), "a")
}
