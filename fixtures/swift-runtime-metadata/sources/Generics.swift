// Generic signatures, protocols, conformances and opaque types. Compiled only, never run.
import CoreGraphics
import Foundation

// MARK: - Protocols

public protocol Marked {}
public protocol Pinned {}
public protocol Refined: Marked, Pinned {}
public protocol ClassBound: AnyObject {}

public protocol Keyed {
    associatedtype Key: Hashable
    associatedtype Value
}

public protocol Indexed {
    associatedtype Item
    associatedtype Position: Comparable = Int
    associatedtype Unbounded
}

public protocol Container<Element>: Indexed {
    associatedtype Element: Hashable
    var count: Int { get }
    var current: Element { get set }
    static var placeholder: Element { get }
    static func make(_ count: Int) -> Self
    init()
    mutating func push(_ element: Element)
    func load() async throws -> Element
    func peek() async -> Element?
    func check() throws
    subscript(position: Int) -> Element { get }
}

public protocol Mapping<Key, Value> {
    associatedtype Key
    associatedtype Value
}

public protocol Borrowed: ~Copyable {
    func touch()
}

public protocol Carrier<Cargo>: ~Copyable {
    associatedtype Cargo: ~Copyable
}

// MARK: - Parameters and nesting

public struct One<T> { var value: T }
public struct Three<A, B, C> {
    var first: A
    var second: B
    var third: C
}
public final class Link<Element> {
    var element: Element?
    var next: Link<Element>?
}
public enum Either<Left, Right> {
    case left(Left)
    case right(Right)
}

public struct Outer<T> {
    public struct Inner<U> {
        var outer: T
        var inner: U
    }
    public struct Flat {
        var value: T
    }
    var inner: Inner<Int>?
    var flat: Flat?
}

public struct Level<A> {
    public struct Next<B> {
        public struct Last<C> {
            var all: (A, B, C)
        }
    }
}

public class Owner<Values: Sequence> {
    struct Cursor { var iterator: Values.Iterator }
    enum State {
        case idle
        case busy(Values.Element)
    }
    var cursor: Cursor?
    var state: State?
}

public enum Namespace {
    public struct Within<T> { var value: T }
}

extension Outer where T == Int {
    public struct Counted { var number: T }
}
extension Outer where T: Hashable {
    public struct Hashed { var keys: Set<T> }
}
extension Array where Element: Equatable {
    public struct Tracker { var seen: [Element] }
}
extension Optional {
    public struct Note { var flag: Bool }
}
extension Int {
    public struct Units { var raw: Int }
}

// MARK: - Requirements

public struct Conforming<T: Hashable & Comparable> { var value: T }
public struct SameConcrete<S: Sequence> where S.Element == String { var strings: S }
public struct SameParameters<A: Sequence, B: Sequence> where A.Element == B.Element {
    var first: A
    var second: B
}
public class Ancestor {}
public struct Subclassed<T: Ancestor> { var value: T }
public struct ObjectOnly<T: AnyObject> { weak var value: T? }
public struct BoundByProtocol<T: ClassBound> { var value: T }
public struct Associated<K: Keyed> where K.Value: Equatable {
    var key: K.Key
    var value: K.Value
}
public struct NestedAssociated<S: Sequence> where S.Element: Sequence, S.Element.Element: Hashable {
    var unique: Set<S.Element.Element>
    var walkers: [S.Element.Iterator]
}
public struct Copying<T: NSCopying> { var value: T }
public struct Refinement<T: Refined> { var value: T }
public struct ContainerPair<C: Container> where C.Position == Int, C.Item == C.Element {
    var container: C
    var item: C.Item
}

// MARK: - Parameter packs

public struct Bundle<each T> { var values: (repeat each T) }
public struct Sets<each T: Hashable> { var values: (repeat Set<each T>) }
public struct Pairing<each A> {
    public struct With<each B> {
        var first: (repeat each A)
        var second: (repeat each B)
    }
}
extension Pairing {
    public struct Zipped<each B> where (repeat (each A, each B)): Any {
        var pairs: (repeat (each A, each B))
    }
}
public struct PackFunctions<each T> {
    var function: (repeat each T) -> (repeat (each T)?)
}

// MARK: - Value parameters

public struct FixedBuffer<let count: Int, Element> { var storage: InlineArray<count, Element> }
public struct Sized<let width: Int, let height: Int> { var cells: InlineArray<width, InlineArray<height, UInt8>> }

// MARK: - Suppressed conformances

public struct Unique<T: ~Copyable>: ~Copyable { var value: T }
extension Unique: Copyable where T: Copyable {}
public struct Phantom<T: ~Copyable & ~Escapable> { var count: Int }
public enum Scoped<T: ~Escapable>: ~Escapable {
    case outside
    case inside(T)
}
extension Scoped: Escapable where T: Escapable {}
public enum Perhaps<T: ~Copyable>: ~Copyable {
    case nothing
    case something(T)
}
extension Perhaps: Copyable where T: Copyable {}
public struct Holding<T: Borrowed & ~Copyable>: ~Copyable { var value: T }

// MARK: - Conformances

extension One: Equatable where T: Equatable {}
extension One: Hashable where T: Hashable {}
extension Three: Marked where A: Marked, B == Int, C: Sequence, C.Element: Pinned {}
extension Int: @retroactive Identifiable {
    public var id: Int { self }
}
extension NSString: Marked {}
extension CGPoint: Marked {}

@MainActor public final class Screen {}
extension Screen: @MainActor Marked {}
extension Screen: Pinned {}
public struct Refinedness: Refined {}

extension Outer: Keyed {
    public typealias Key = Int
    public typealias Value = Outer<[T]>.Inner<T?>
}

extension Level: Mapping {
    public typealias Key = Level<A>.Next<A?>.Last<[A]>
    public typealias Value = Either<Outer<A>.Flat, Three<A, Int, Link<A>>>
}

public struct Shelf: Container {
    public typealias Item = String
    public typealias Unbounded = One<One<String>>
    var items: [String] = []
    public var count: Int { items.count }
    public var current: String {
        get { items.first ?? "" }
        set { items = [newValue] }
    }
    public static var placeholder: String { "" }
    public static func make(_ count: Int) -> Shelf { Shelf() }
    public init() {}
    public mutating func push(_ element: String) { items.append(element) }
    public func load() async throws -> String { current }
    public func peek() async -> String? { items.first }
    public func check() throws {}
    public subscript(position: Int) -> String { items[position] }
}

public struct Parcel: Carrier {
    public typealias Cargo = Ticket
}
public struct Ticket: ~Copyable { var number: Int }

// MARK: - Opaque types

public func makeShape() -> some Marked { Refinedness() }

public func makeGeneric<T: Hashable>(_ value: T) -> some Equatable { One(value: value) }

public func makeTwo() -> (some Marked, some Equatable) { (Refinedness(), 1) }

public func makeContainer() -> some Container<String> { Shelf() }

public struct Zip<Values>: Marked { var values: Values }

public func makeZip<each A, each B>(_ a: repeat each A, and b: repeat each B) -> some Marked
where (repeat (each A, each B)): Any {
    Zip(values: (repeat (each a, each b)))
}

public struct Factory {
    public var shape: some Marked { Refinedness() }
    public subscript(index: Int) -> some Equatable { index }
    public func make<T: Marked>(_ value: T) -> some Marked { Refinedness() }
}

public protocol Producing {
    associatedtype Output: Marked
    var output: Output { get }
}

public struct Producer: Producing {
    public var output: some Marked { Refinedness() }
}

// The compiler cannot substitute the underlying type of a dynamic declaration,
// so fields that use these keep a reference to the opaque type itself.
public struct DynamicProducer: Producing {
    public dynamic var output: some Marked { Refinedness() }
}

public struct Cache {
    var own: some Marked = Refinedness()
    let ownList: [some Equatable] = [1]
    var optionalOwn: (some Marked)? = Refinedness()
    var borrowed: Producer.Output?
    var borrowedList: [Producer.Output] = []
    var keyed: [Int: Producer.Output] = [:]
    var unsubstituted: DynamicProducer.Output?
    var unsubstitutedList: [DynamicProducer.Output] = []
}

// MARK: - Existentials over own parameters

public struct Boxes<Value: Hashable, Other> {
    var container: any Container<Value>
    var mapping: any Mapping<Value, [Other]>
    var nested: any Mapping<One<Value>, any Mapping<Other, Value>>
    var metatype: any Container<Value>.Type
}
