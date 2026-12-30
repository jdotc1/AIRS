// Field types that need a newer runtime than the deployment target. Compiled only, never run.

public protocol One<A> { associatedtype A }
public struct Failure: Error {}

@available(macOS 13, *)
public struct Existentials {
    var one: any One<Int>
    var optional: (any One<String>)?
    var list: [any One<Int>]
}

@available(macOS 14, *)
public struct Packed<each T> {
    var values: (repeat each T)
    var function: (repeat each T) -> Void
}

@available(macOS 14, *)
public struct Unpacked {
    var concrete: Packed<Int, String>
}

@available(macOS 15, *)
public struct Throwing {
    var typed: () throws(Failure) -> Void
    var asynchronous: (Int) async throws(Failure) -> Int
}

public struct Ordinary {
    var count: Int
}
