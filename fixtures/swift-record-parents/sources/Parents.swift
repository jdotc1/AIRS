// Owned, compile-only: types at every depth that the context table tells apart.
public struct Outer {
    public struct Inner {
        public struct Deep { var value = 0 }
    }
}

public struct Box<T> {
    public struct Lid<U> { var first: T; var second: U }
    public enum Plain { case one }
}

extension Int {
    public struct Added { var value = 0 }
}

extension Array where Element: Equatable {
    public struct Tail { var value = 0 }
}

extension Sequence {
    public typealias Nothing = Never
}

private struct X { var number = 1 }

private final class Y { var number = 1 }

public func local(_ seed: Int) -> [Any] {
    struct InFunction { var value: Int }
    struct AlsoInFunction { var value: Int }
    return [InFunction(value: seed), AlsoInFunction(value: seed), X(), Y()]
}
