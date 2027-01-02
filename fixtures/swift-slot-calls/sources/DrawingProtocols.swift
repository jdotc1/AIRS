// Shapes, loaders and sinks of a small drawing library, built with library evolution.

public struct Failure: Error {
    public init() {}
}

public protocol Shape {
    func area() -> Int
    func perimeter() -> Int
    var scale: Int { get set }
    static var sides: Int { get }
    static func unit() -> Self
    init(side: Int)
}

extension Shape {
    @inline(never) public func describe() -> Int {
        let a = area()
        let p = perimeter()
        return a &+ p &+ Self.sides
    }
    @inline(never) public mutating func grow() {
        bump(&scale)
    }
}

public protocol Solid: Shape {
    func volume(_ height: Int) -> Int
}

extension Solid {
    @inline(never) public func weigh(_ height: Int) -> Int {
        volume(height) &* area()
    }
}

public protocol Named: AnyObject {
    func label() -> Int
    var rank: Int { get set }
}

public protocol Loader {
    func load(_ key: Int) async -> Int
    func check(_ key: Int) throws -> Int
    func fetch(_ key: Int) async throws -> Int
}

public protocol Container<Element> {
    associatedtype Element: Shape
    var count: Int { get }
    func element(at index: Int) -> Element
}

public protocol Sink {
    mutating func accept(_ value: Int)
    var total: Int { get }
}

public protocol Summary {
    func value() -> Int
}

public protocol Visitor {
    associatedtype Output: Summary
    func visit(_ side: Int) -> Output
}

@inline(never) public func bump(_ value: inout Int) { value &+= 1 }

public struct Square: Solid {
    public var scale = 1
    public var side: Int
    public init(side: Int) { self.side = side }
    public static var sides: Int { 4 }
    public static func unit() -> Square { Square(side: 1) }
    @inline(never) public func area() -> Int { side &* side &* scale }
    @inline(never) public func perimeter() -> Int { side &* 4 }
    @inline(never) public func volume(_ height: Int) -> Int { area() &* height }
}

public struct Circle: Shape {
    public var scale = 1
    public var radius: Int
    public init(side: Int) { radius = side }
    public static var sides: Int { 0 }
    public static func unit() -> Circle { Circle(side: 1) }
    @inline(never) public func area() -> Int { radius &* radius &* 3 }
    @inline(never) public func perimeter() -> Int { radius &* 6 }
}

public struct Framed<Content> {
    public var content: Content
    public var border = 2
    public init(_ content: Content) { self.content = content }
}

extension Framed: Shape where Content: Shape {
    public var scale: Int {
        get { content.scale }
        set { content.scale = newValue }
    }
    public static var sides: Int { Content.sides }
    public static func unit() -> Framed { Framed(Content.unit()) }
    public init(side: Int) { self.init(Content(side: side)) }
    @inline(never) public func area() -> Int { content.area() &+ border }
    @inline(never) public func perimeter() -> Int { content.perimeter() &+ border }
}

public final class Token: Named {
    public var rank = 1
    public init() {}
    @inline(never) public func label() -> Int { rank &* 11 }
}

public final class Marker: Named {
    public var rank = 2
    public init() {}
    @inline(never) public func label() -> Int { rank &* 13 }
}

public struct Row<Item: Shape>: Container {
    public var items: [Item]
    public init(_ items: [Item]) { self.items = items }
    public var count: Int { items.count }
    @inline(never) public func element(at index: Int) -> Item { items[index] }
}

public struct Adder: Sink {
    public var total = 0
    public init() {}
    @inline(never) public mutating func accept(_ value: Int) { total &+= value }
}

public struct Maximum: Sink {
    public var total = 0
    public init() {}
    @inline(never) public mutating func accept(_ value: Int) { total = max(total, value) }
}

@inline(never) public func totalArea(_ shapes: [any Shape]) -> Int {
    var sum = 0
    for shape in shapes {
        sum &+= shape.area()
    }
    return sum
}

@inline(never) public func measureSolid(_ solid: any Solid) -> Int {
    solid.volume(2) &+ solid.area() &+ solid.perimeter()
}

@inline(never) public func fill<S: Sink>(_ sink: inout S, from shape: some Shape) {
    sink.accept(shape.area())
    sink.accept(shape.perimeter())
}

@inline(never) public func drain(_ sink: inout any Sink, _ values: [Int]) -> Int {
    for value in values {
        sink.accept(value)
    }
    return sink.total
}

@inline(never) public func largest<C: Container>(_ container: C) -> Int {
    var best = 0
    for index in 0..<container.count {
        let item = container.element(at: index)
        best = max(best, item.area())
    }
    return best
}

@inline(never) public func firstArea(_ container: any Container<Square>) -> Int {
    container.count == 0 ? 0 : container.element(at: 0).side
}

@inline(never) public func report<V: Visitor>(_ visitor: V, _ side: Int) -> Int {
    visitor.visit(side).value()
}

@inline(never) public func sumLabels(_ a: any Named, _ b: any Named) -> Int {
    let first = a.label()
    let second = b.label()
    a.rank &+= second
    return first &+ a.rank
}

@inline(never) public func loadAll<L: Loader>(_ loader: L) async throws -> Int {
    let a = await loader.load(1)
    let b = try loader.check(a)
    let c = try await loader.fetch(b)
    return a &+ b &+ c
}

@inline(never) public func rebuild<S: Shape>(_ type: S.Type, side: Int) -> Int {
    var made = S(side: side)
    made.grow()
    return made.describe() &+ S.unit().area()
}
