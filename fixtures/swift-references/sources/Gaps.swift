// Opaque results that only code refers to, so that no list and no record leads to their descriptors.
public protocol Shape { func sides() -> Int }
public struct Square: Shape { public func sides() -> Int { 4 } }

// Nothing in this module calls these.
public func unused() -> some Shape { Square() }
public func several<T: Shape>(_ value: T) -> (some Shape, some Equatable) { (value, 1) }

// Results that need not be copyable.
public protocol Holder: ~Copyable { func held() -> Int }
public struct Token: Holder, ~Copyable { public func held() -> Int { 1 } }
public func token() -> some Holder & ~Copyable { Token() }
public func tokens<T: Shape>(_ value: T) -> some Holder & ~Copyable { Token() }

// Extensions of a protocol of this module and of types of another one: each has a context of its own, and the
// functions with generic parameters have anonymous ones.
extension Shape {
    public func framed() -> some Shape { self }
    public func paired<Other: Shape>(with other: Other) -> some Shape { other }
}
extension Sequence where Element: Shape {
    public func outlined() -> some Sequence<Element> { self }
    public func outlined<Other: Shape>(as other: Other) -> some Sequence { [other] }
}
extension Array {
    public var doubled: some Collection { self + self }
}

// Called, and inside a private type.
private struct Hidden {
    var shape: some Shape { Square() }
    func wrapped<T: Shape>(_ value: T) -> some Shape { value }
}
public func used() -> Int {
    Hidden().shape.sides() + Hidden().wrapped(Square()).sides() + unused().sides() + token().held()
}
