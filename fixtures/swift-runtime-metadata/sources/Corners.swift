// Cases the other sources leave out. Compiled only, never run.

public protocol Marked {}

// MARK: - Payloads without a size, beside sized payloads and cases with no type

public struct Hollow {}

public enum Payloads {
    case number(Int)
    case nothing(())
    case bare
    case never(Never)
    case empty(Hollow)
    case last
}

public enum OnlyEmpty {
    case nothing(())
    case other
}

public enum GenericEmpty<T> {
    case value(T)
    case nothing(())
    case none
}

// MARK: - Types nested in extensions of a nested generic type

public struct Outer<T> {
    public struct Inner<U> {
        var value: (T, U)
        public struct Third<V> { var value: V }
    }
}

extension Outer.Inner where U: Equatable {
    public struct Deep<V> { var value: (T, U, V) }
    public enum Choice {
        case one(U)
        case two(T)
    }
}

extension Outer.Inner {
    public struct Unconstrained<V> { var value: (T, U, V) }
}

extension Outer.Inner where T == Int {
    public struct Numbered<W> { var value: (U, W) }
}

extension Outer.Inner.Third where T == U {
    public struct Same<W> { var value: (T, V, W) }
}

// MARK: - Types in extensions of standard types

extension Array {
    public struct Cursor { var element: Element; var offset: Int }
}

extension Optional {
    public struct Note { var value: Wrapped }
}

extension Dictionary {
    public struct Entry { var key: Key; var value: Value }
}

extension Dictionary where Value == String {
    public struct Title { var key: Key }
}

// MARK: - Thirty parameters

public struct Wide<A, B, C, D, E, F, G, H, I, J, K, L, M, N, O, P, Q, R, S, T, U, V, W, X, Y, Z, AB, BB, CB, DB> {
    var last: (Y, Z, AB, BB, CB, DB)
    var tail: DB
    var same: (A, A, B, B)
}

// MARK: - Inverted requirements

public protocol Tokenish: ~Copyable {
    func use()
}

public protocol Viewish: ~Copyable, ~Escapable {
    associatedtype Part: ~Copyable
    func use()
}

public struct Box<T: ~Copyable>: ~Copyable {
    var value: T
}
extension Box: Copyable where T: Copyable {}
extension Box: Marked {}

public struct Both<T: ~Copyable, U: ~Copyable>: ~Copyable {
    var first: T
    var second: U
}
extension Both: Copyable where T: Copyable, U: Copyable {}
extension Both: Equatable where T: Equatable, U: Equatable {
    public static func == (a: Both, b: Both) -> Bool { a.first == b.first && a.second == b.second }
}

public enum Keyed<K: ~Copyable & ~Escapable>: ~Copyable, ~Escapable {}
extension Keyed: Copyable where K: Copyable & ~Escapable {}
extension Keyed: Escapable where K: Escapable & ~Copyable {}
extension Keyed: Tokenish where K: ~Copyable, K: Escapable {
    public func use() {}
}

// MARK: - Raw identifiers

public struct `My Type`: Tokenish {
    var `a b`: Int
    public func use() {}
}

public enum `Kind Of`<T> {
    case `one two`(T)
    case `three four`
}

public struct RawNames {
    var `x y`: `Kind Of`<`My Type`>
}

// MARK: - Opaque results

public struct Maker<T: Equatable> {
    var stored: T
    public var opaque: some Equatable { stored }
    public func many<U: Marked>(_ value: U) -> (some Marked, some Equatable) { (value, stored) }
    public var several: some Marked & Sendable & Equatable { Plainly() }
}

public struct Plainly: Marked, Equatable, Sendable {}

public func pass<T: Marked>(_ value: T) -> some Marked {
    value
}

public struct Conditional {
    public var shape: some Marked {
        if #available(macOS 99, *) { return NewShape() }
        return OldShape()
    }
}
public struct NewShape: Marked {}
public struct OldShape: Marked {}
