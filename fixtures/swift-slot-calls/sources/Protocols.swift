// Calls through protocol witness tables. One dynamic call to a source line.

public protocol Drawable {
    func draw() -> Int
    var tag: Int { get set }
    static func make() -> Self
}
public protocol Refined: Drawable {
    func refine(_ x: Int) -> Int
}
public protocol Owner: AnyObject {
    func own() -> Int
}
public protocol Holder {
    associatedtype Item: Drawable
    var item: Item { get }
}
public protocol Loader {
    func load(_ x: Int) async -> Int
    func check(_ x: Int) throws -> Int
    func fetch(_ x: Int) async throws -> Int
}
protocol Hidden {
    func peek() -> Int
}

public struct Failure: Error {}

public struct Dot: Refined {
    public var tag = 1
    @inline(never) public init() {}
    @inline(never) public func draw() -> Int { tag }
    @inline(never) public static func make() -> Dot { Dot() }
    @inline(never) public func refine(_ x: Int) -> Int { x &+ tag }
}
public final class Pen: Refined, Owner, Loader {
    public var tag = 2
    @inline(never) public init() {}
    @inline(never) public func draw() -> Int { tag &* 2 }
    @inline(never) public static func make() -> Pen { Pen() }
    @inline(never) public func refine(_ x: Int) -> Int { x &* tag }
    @inline(never) public func own() -> Int { tag }
    @inline(never) public func load(_ x: Int) async -> Int { x &+ 1 }
    @inline(never) public func check(_ x: Int) throws -> Int { if x < 0 { throw Failure() }; return x }
    @inline(never) public func fetch(_ x: Int) async throws -> Int { x &+ 2 }
}
public struct Wrapper<Wrapped> {
    public var wrapped: Wrapped
    public var tag = 3
}
extension Wrapper: Drawable where Wrapped: Drawable {
    @inline(never) public func draw() -> Int {
        wrapped.draw()
    }
    @inline(never) public static func make() -> Wrapper<Wrapped> {
        Wrapper(wrapped: Wrapped.make())
    }
}
public struct Shelf: Holder {
    public var item = Dot()
    public init() {}
}
struct First: Hidden {
    @inline(never) func peek() -> Int { 1 }
}
struct Second: Hidden {
    @inline(never) func peek() -> Int { 2 }
}

@inline(never) public func drawExistential(_ d: any Drawable) -> Int {
    d.draw()
}
@inline(never) public func drawOpaque(_ d: some Drawable) -> Int {
    d.draw()
}
@inline(never) public func drawGeneric<T: Drawable>(_ d: T) -> Int {
    d.draw()
}
@inline(never) public func readTag(_ d: any Drawable) -> Int {
    d.tag
}
@inline(never) public func writeTag(_ d: inout any Drawable) {
    d.tag = 7
}
@inline(never) func increment(_ v: inout Int) { v &+= 1 }
@inline(never) public func modifyTag<T: Drawable>(_ d: inout T) {
    increment(&d.tag)
}
@inline(never) public func makeGeneric<T: Drawable>(_ t: T.Type) -> T {
    t.make()
}
@inline(never) public func refineExistential(_ d: any Refined) -> Int {
    d.refine(3)
}
@inline(never) public func inherited(_ d: any Refined) -> Int {
    d.draw()
}
@inline(never) public func inheritedGeneric<T: Refined>(_ d: T) -> Int {
    d.draw()
}
@inline(never) public func ownClassBound(_ o: any Owner) -> Int {
    o.own()
}
@inline(never) public func ownGeneric<T: Owner>(_ o: T) -> Int {
    o.own()
}
@inline(never) public func associated<H: Holder>(_ h: H) -> Int {
    let item = h.item
    return item.draw()
}
@inline(never) public func wrapped(_ n: Int) -> Int {
    drawExistential(Wrapper(wrapped: Dot()))
}
@inline(never) public func loadRequirement(_ l: any Loader) async -> Int {
    await l.load(4)
}
@inline(never) public func checkRequirement<L: Loader>(_ l: L) throws -> Int {
    try l.check(4)
}
@inline(never) public func fetchRequirement(_ l: any Loader) async throws -> Int {
    try await l.fetch(4)
}
@inline(never) func peek(_ h: any Hidden) -> Int {
    h.peek()
}
public func drivePeek(_ n: Int) -> Int {
    let h: any Hidden = n == 0 ? First() : Second()
    return peek(h)
}
@inline(never) public func exactLocal() -> Int {
    let d: any Drawable = Dot()
    return d.draw()
}
