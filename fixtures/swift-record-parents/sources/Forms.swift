// Owned, compile-only: a private class with a method table behind an anonymous context, and type strings
// that hold several symbolic references, one of them to a metadata accessor function. Built for macOS 12,
// whose runtime cannot read a constrained existential, so the compiler names such a type by an accessor.
import Foundation

public protocol Holding<Held> { associatedtype Held }

private class Direct {
    var count = 0
    func add() { count += 1 }
    func take() -> Int { count }
}

private struct Shell {
    class Nested {
        var count = 0
        func add() { count += 1 }
    }
}

public struct Pair<Left, Right> { var left: Left; var right: Right }

private struct Hidden { var value = 0 }

@available(macOS 13, *)
public struct Mixed {
    private var direct: Pair<Hidden, Pair<any Holding<Int>, Hidden>>
    private var inside: [Pair<Direct, Hidden>]
    private var nested: Pair<Shell.Nested, Direct>
}

// Singleton initialization of several payloads: the descriptor states where the payload size is kept.
public enum Sized { case one(URL), two(URL, Int), none }
public enum SizedGeneric<Element> { case one(Element), two(Element, Element), none }

public func keep() -> [Any] { [Direct(), Shell.Nested(), Hidden()] }
