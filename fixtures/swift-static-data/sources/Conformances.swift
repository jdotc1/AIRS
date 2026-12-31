// Every form of protocol conformance descriptor. Compiled, linked and stripped; never run.
import Foundation

public protocol Named { var name: Int { get } }
public protocol Marked {}
public protocol Refined: Named { func refined() -> Int }
public protocol Holder {
    associatedtype Item: Named
    var item: Item { get }
}
public protocol Loose: ~Copyable {}
public protocol Fleeting: ~Copyable, ~Escapable {}
public protocol Counted: ~Copyable {}
private protocol Hidden { func hidden() -> Int }
@objc public protocol Visible { func visible() -> Int }

// Static witness tables.
public struct Plain: Named { public var name: Int { 1 } }
public enum Choice: Named { case a, b; public var name: Int { 2 } }
public class Base: Named { public var name: Int { 3 } }
public final class Leaf: Named { public var name: Int { 4 } }
public struct Wrapper<T>: Marked { public var value: T? }

// Conditional conformances.
public struct Box<T> { public var value: T? }
extension Box: Named where T: Named { public var name: Int { 5 } }
public struct Several<A, B, C> { public var a: A? }
extension Several: Marked where A: Named, A: Marked, B == Int, C: Base {}
public struct Objects<T> {}
extension Objects: Marked where T: AnyObject {}
public struct Associated<T: Holder> {}
extension Associated: Marked where T.Item == Plain {}
public struct Bundle<each T> {}
extension Bundle: Marked where repeat each T: Named {}

// Inverse requirements.
public struct Unique<T: ~Copyable>: ~Copyable {}
extension Unique: Loose where T: ~Copyable {}
extension Unique: Counted where T: ~Copyable, T: Loose {}
public enum Scoped<T: ~Copyable & ~Escapable>: ~Copyable, ~Escapable {}
extension Scoped: Fleeting where T: ~Copyable, T: ~Escapable {}
public struct Pair<T: ~Copyable, U: ~Escapable>: ~Copyable {}
extension Pair: Loose where T: ~Copyable, U: ~Escapable {}

// Associated types, associated conformances and inherited protocols.
public struct Shelf: Holder { public var item: Plain { Plain() } }
public struct Rack<Element: Named>: Holder { public var item: Element }
public struct Better: Refined {
    public var name: Int { 6 }
    public func refined() -> Int { 7 }
}

// Resilient witnesses: protocols of the standard library.
public struct Key: Hashable, Comparable, Codable {
    public var value: Int
    public static func < (a: Key, b: Key) -> Bool { a.value < b.value }
}
public enum Failure: Error { case one }
public struct Countdown: Sequence, IteratorProtocol {
    public var at: Int
    public mutating func next() -> Int? { nil }
}
public struct Generic<T: Hashable>: Hashable { public var value: T }

// Retroactive, types of another module, Objective-C classes and imported C types.
extension Int: @retroactive Identifiable { public var id: Int { self } }
extension NSNumber: @retroactive Identifiable { public var id: Int { intValue } }
extension Int: Named { public var name: Int { self } }
extension Array: Marked where Element: Marked {}
extension NSString: Named { public var name: Int { length } }
public class Bridged: NSObject, Named, Visible {
    public var name: Int { 8 }
    public func visible() -> Int { 9 }
}
extension timespec: Named { public var name: Int { tv_sec } }
extension qos_class_t: Named { public var name: Int { 10 } }

// Global actor isolation.
@MainActor public final class OnMain: @MainActor Named { public var name: Int { 11 } }
public struct Isolated<T>: @MainActor Marked {}

private struct Secret: Hidden { func hidden() -> Int { 12 } }

// Uses that pass the descriptors to the runtime.
@inline(never) public func named<T: Named>(_ value: T) -> any Named { value }
@inline(never) public func marked<T: Marked>(_ type: T.Type) -> any Marked.Type { type }
@inline(never) public func hashed<T: Hashable>(_ value: T) -> AnyHashable { AnyHashable(value) }
public func boxed<T: Named>(_ value: Box<T>) -> any Named { value }
public func several<A: Named & Marked, C: Base>(_ a: A.Type, _ c: C.Type) -> any Marked.Type { marked(Several<A, Int, C>.self) }
public func objects<T: AnyObject>(_ type: T.Type) -> any Marked.Type { marked(Objects<T>.self) }
public func associated<T: Holder>(_ type: T.Type) -> any Marked.Type where T.Item == Plain { marked(Associated<T>.self) }
public func packed() -> any Marked.Type { marked(Bundle<Plain, Leaf>.self) }
public func listed() -> any Marked.Type { marked([Wrapper<Int>].self) }
@inline(never) public func loose<T: Loose & ~Copyable>(_ type: T.Type) -> any (Loose & ~Copyable).Type { type }
public func unique() -> any (Loose & ~Copyable).Type { loose(Unique<Int>.self) }
public func paired() -> any (Loose & ~Copyable).Type { loose(Pair<Int, Int>.self) }
public func imported(_ value: ComparisonResult, _ kind: URLFileResourceType) -> [AnyHashable] { [hashed(value), hashed(kind)] }
public func generic(_ value: Int) -> AnyHashable { hashed(Generic(value: value)) }
public func secret() -> Any { let value: any Hidden = Secret(); return value.hidden() }
