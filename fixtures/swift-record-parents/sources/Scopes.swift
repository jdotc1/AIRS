// Private types in generic scopes: the anonymous context around each repeats the type's whole signature.
private struct Solo<T> {
    var v: T
    struct Nested { var w: T }
}

public struct Out<A> {
    private struct In<B> { var b: B? }
    private struct Plain { var a: A? }
    public func use() -> Any { (In<Int>(), Plain()) }
}

public func keep() -> Any { (Solo<Int>(v: 1), Solo<Int>.Nested(w: 2)) }
