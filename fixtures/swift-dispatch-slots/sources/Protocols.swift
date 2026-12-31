nonisolated(unsafe) private var sink = 0
@inline(never) public func record(_ value: Int) { sink &+= value }

public protocol Named { var name: String { get }; func greet() -> String }
public protocol Aged: Named { var age: Int { get set }; static func unit() -> String }
public protocol Keyed { associatedtype Key: Hashable; var key: Key { get }; func matches(_ other: Key) -> Bool }
public protocol Loader { func load() async -> Int; func fetch() async throws -> Int; func check() throws; static func start() async }
public protocol Holder: AnyObject { func hold(_ value: Int) }
public protocol Summed { func sum() -> Int; func twice() -> Int }
extension Summed { public func twice() -> Int { sum() &* 2 } }
public protocol Container { associatedtype Item: Named; var first: Item { get }; init(first: Item) }
private protocol Secret { func secret() -> Int }

public struct Person: Aged, Keyed, Equatable, Hashable {
    public var name: String
    public var age: Int
    public init(name: String, age: Int) { self.name = name; self.age = age }
    public func greet() -> String { "hi " + name }
    public static func unit() -> String { "years" }
    public var key: String { name }
    public func matches(_ other: String) -> Bool { other == name }
}

public enum Color: Named, Hashable {
    case red, green, custom(String)
    public var name: String { if case .custom(let s) = self { return s }; return "color" }
    public func greet() -> String { "color " + name }
}

public final class Counter: Holder, Loader, Summed, Secret {
    public var total = 0
    public init() {}
    public func hold(_ value: Int) { total &+= value }
    public func load() async -> Int { total }
    public func fetch() async throws -> Int { total &+ 1 }
    public func check() throws { if total < 0 { throw CancellationError() } }
    public static func start() async { record(5) }
    public func sum() -> Int { total }
    fileprivate func secret() -> Int { total &* 13 }
}

public struct Wrapper<T> { public var value: T; public init(_ value: T) { self.value = value } }
extension Wrapper: Named where T: Named {
    public var name: String { "wrapped " + value.name }
    public func greet() -> String { value.greet() }
}
extension Wrapper: Equatable where T: Equatable {}
extension Wrapper: Summed { public func sum() -> Int { MemoryLayout<T>.size } }

public struct People: Container, Sequence {
    public var first: Person
    public init(first: Person) { self.first = first }
    public func makeIterator() -> CollectionOfOne<Person>.Iterator { CollectionOfOne(first).makeIterator() }
}

@inline(never) public func useNamed(_ value: any Named) -> Int { value.name.count &+ value.greet().count }
@inline(never) public func useAged<T: Aged>(_ value: inout T) -> Int { value.age &+= 1; return T.unit().count &+ value.age }
@inline(never) public func useKeyed<T: Keyed>(_ value: T) -> Bool { value.matches(value.key) }
@inline(never) public func useLoader<T: Loader>(_ value: T) async throws -> Int {
    await T.start(); try value.check(); let a = await value.load(); return try await value.fetch() &+ a
}
@inline(never) public func useHolder(_ value: any Holder) { value.hold(1) }
@inline(never) public func useSummed(_ values: [any Summed]) -> Int { values.reduce(0) { $0 &+ $1.sum() &+ $1.twice() } }
@inline(never) public func useContainer<C: Container>(_ value: C) -> String { C(first: value.first).first.name }
@inline(never) public func useEquatable<T: Equatable>(_ a: T, _ b: T) -> Bool { a == b }
@inline(never) public func useHashable<T: Hashable>(_ a: T) -> Int { Set([a, a]).count }
@inline(never) public func useSequence<S: Sequence>(_ s: S) -> Int { var n = 0; for _ in s { n &+= 1 }; return n }
@inline(never) private func useSecret(_ value: any Secret) -> Int { value.secret() }

public func exercise(_ name: String) async throws -> Int {
    var person = Person(name: name, age: 3)
    let counter = Counter()
    useHolder(counter)
    record(useNamed(person) &+ useNamed(Color.custom(name)) &+ useNamed(Wrapper(person)) &+ useAged(&person))
    record(useKeyed(person) ? 1 : 0)
    record(useSummed([counter, Wrapper(1), Wrapper(person)]) &+ useSecret(counter))
    record(useContainer(People(first: person)).count &+ useSequence(People(first: person)))
    record(useEquatable(person, person) && useEquatable(Wrapper(1), Wrapper(2)) ? 1 : 0)
    record(useHashable(person) &+ useHashable(Color.red))
    return try await useLoader(counter)
}
