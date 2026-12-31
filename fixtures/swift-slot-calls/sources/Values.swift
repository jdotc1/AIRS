// Value witness calls made by unspecialized generic code.

public enum Choice<T> {
    case value(T)
    case first
    case second
}
public enum Pair<T> {
    case left(T)
    case right(T)
}

@inline(never) public func duplicate<T>(_ x: T) -> (T, T) {
    (x, x)
}
@inline(never) public func discard<T>(_ x: consuming T) {
}
@inline(never) public func replace<T>(_ target: inout T, _ value: T) {
    target = value
}
@inline(never) public func initialize<T>(_ p: UnsafeMutablePointer<T>, _ value: T) {
    p.initialize(to: value)
}
@inline(never) public func take<T>(_ p: UnsafeMutablePointer<T>) -> T {
    p.move()
}
@inline(never) public func assignTake<T>(_ p: UnsafeMutablePointer<T>, _ value: consuming T) {
    p.pointee = value
}
@inline(never) public func wrap<T>(_ x: T) -> Choice<T> {
    .value(x)
}
@inline(never) public func empty<T>(_ t: T.Type) -> Choice<T> {
    .second
}
@inline(never) public func tagOf<T>(_ c: Choice<T>) -> Int {
    switch c {
    case .value: return 0
    case .first: return 1
    case .second: return 2
    }
}
@inline(never) public func side<T>(_ p: Pair<T>) -> Int {
    switch p {
    case .left: return 0
    case .right: return 1
    }
}
@inline(never) public func unwrap<T>(_ o: T?, or fallback: T) -> T {
    if let o { return o }
    return fallback
}
