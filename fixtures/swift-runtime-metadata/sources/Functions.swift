// Field types that exercise printing. Compiled only, never run.

public protocol P {}
public protocol Q {}
public protocol One<A> { associatedtype A }
public protocol Two<A, B> {
    associatedtype A
    associatedtype B
}
public class Base {}
public struct Failure: Error {}

// MARK: - Function types

public struct Effects {
    var sendable: @Sendable (Int) -> Void
    var asynchronous: (Int) async -> Int
    var throwing: () throws -> Void
    var both: @Sendable () async throws -> Int
    var typed: () throws(Failure) -> Void
    var typedAsync: (Int) async throws(Failure) -> Int
    var main: @MainActor (Int) -> Void
    var erased: @isolated(any) () async -> Void
    var caller: nonisolated(nonsending) (Int) async -> Void
}

public struct Parameters {
    var sendingIn: (sending Base) -> Void
    var sendingOut: () -> sending Base
    var exclusive: (inout Int) -> Void
    var borrowed: (borrowing String) -> Void
    var consumed: (consuming String) -> Void
    var isolatedActor: (isolated any Actor) -> Void
    var deferred: (@autoclosure () -> Int) -> Void
    var variadic: (Int...) -> Void
    var mixed: (Int, inout String, borrowing Base, Double...) -> Bool
}

public struct Higher {
    var returns: (Int) -> (String) -> Bool
    var takes: ((Int) -> Int) -> Void
    var optional: ((Int) -> Int)?
    var many: [(Int) -> Int]
    var escaping: (@escaping () -> Void) -> Void
}

// MARK: - Tuples and metatypes

public struct Tuples {
    var plain: (Int, String)
    var labelled: (x: Int, y: String)
    var partly: (Int, b: String)
    var nested: ((a: Int, b: (c: String, Bool)), d: Double)
    var function: (run: (Int) -> Void, count: Int)
    var empty: ()
}

public struct Metatypes {
    var concrete: Int.Type
    var generic: [String].Type
    var existential: any P.Type
    var protocolType: (any P).Type
    var composed: any (P & Q).Type
    var object: AnyObject.Type
    var anything: Any.Type
    var optional: (any P.Type)?
    var base: Base.Type
}

// MARK: - Existentials

public struct Existentials {
    var one: any P
    var two: any P & Q
    var optional: (any P & Q)?
    var bound: any P & AnyObject
    var subclass: any Base & P
    var object: AnyObject
    var anything: Any
    var error: any Error
    var sendable: any P & Sendable
}

public struct Constrained {
    var one: any One<Int>
    var two: any Two<Int, String>
    var nested: any One<any Two<Int, any One<String>>>
    var optional: (any One<Int>)?
    var list: [any Two<String, Int>]
    var metatype: any One<Int>.Type
}

// MARK: - Value parameters and packs

public struct Sized<let N: Int> {
    var storage: InlineArray<N, UInt8>
}

public struct Values {
    var bytes: InlineArray<4, UInt8>
    var nested: InlineArray<2, InlineArray<3, Int>>
    var positive: Sized<8>
    var negative: Sized<-3>?
}

public struct Packed<each T> {
    var values: (repeat each T)
    var optionals: (repeat (each T)?)
    var function: (repeat each T) -> Void
    var producing: () -> (repeat each T)
    var mixed: (Int, repeat [each T], String) -> Void
}

public struct Unpacked {
    var concrete: Packed<Int, String>
    var empty: Packed< >
}
