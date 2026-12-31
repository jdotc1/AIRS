// Calls of a class on itself, and a call after a switch. One dynamic call to a source line.
// Nothing here but the entry points can be named by another image.

class Node {
    var stored = 1
    @inline(never) func step(_ x: Int) -> Int { x &+ stored }
    @inline(never) func visit(_ x: Int) -> Int {
        let first = step(x)
        return first &* 3
    }
    @inline(never) func check(_ x: Int) throws -> Int { if x < 0 { throw Refusal() }; return x &+ stored }
    @inline(never) func tryVisit(_ x: Int) throws -> Int {
        let first = try check(x)
        return first &* 5
    }
    @inline(never) class func weight(_ x: Int) -> Int { x &+ 1 }
    @inline(never) class func total(_ x: Int) -> Int {
        let first = weight(x)
        return first &* 7
    }
}

final class Left: Node {
    @inline(never) override func step(_ x: Int) -> Int { x &* 2 }
    @inline(never) override func visit(_ x: Int) -> Int { x &- stored }
    @inline(never) override func tryVisit(_ x: Int) throws -> Int { x &- 1 }
    @inline(never) override class func total(_ x: Int) -> Int { x &- 2 }
}

final class Right: Node {
    @inline(never) override func step(_ x: Int) -> Int { x &* 4 }
    @inline(never) override func check(_ x: Int) throws -> Int { if x > 9 { throw Refusal() }; return x &* 6 }
    @inline(never) override class func weight(_ x: Int) -> Int { x &+ 8 }
}

struct Refusal: Error {}

/// The same calls in a class that another image can subclass.
open class Outer {
    public var stored = 2
    public init() {}
    @inline(never) open func step(_ x: Int) -> Int { x &+ stored }
    @inline(never) open func visit(_ x: Int) -> Int {
        let first = step(x)
        return first &* 9
    }
}

public final class OuterLeaf: Outer {
    @inline(never) public override func step(_ x: Int) -> Int { x &* 10 }
    @inline(never) public override func visit(_ x: Int) -> Int { x &- stored }
}

class Choice { var v = 0; @inline(never) func name() -> Int { v } }
final class ChoiceA: Choice { @inline(never) override func name() -> Int { v &+ 11 } }
final class ChoiceB: Choice { @inline(never) override func name() -> Int { v &+ 12 } }
final class ChoiceC: Choice { @inline(never) override func name() -> Int { v &+ 13 } }
final class ChoiceD: Choice { @inline(never) override func name() -> Int { v &+ 14 } }
final class ChoiceE: Choice { @inline(never) override func name() -> Int { v &+ 15 } }
final class ChoiceF: Choice { @inline(never) override func name() -> Int { v &+ 16 } }

@inline(never) public func pick(_ n: Int) -> Int {
    let choice: Choice
    switch n {
    case 0: print("zero"); choice = ChoiceA()
    case 1: print(1.5); choice = ChoiceB()
    case 2: print("two", n); choice = ChoiceC()
    case 3: print([n]); choice = ChoiceD()
    case 4: print(n &* 7); choice = ChoiceE()
    case 5: print(true); choice = ChoiceA()
    default: choice = ChoiceF()
    }
    return choice.name()
}

@inline(never) func node(_ n: Int) -> Node {
    if n == 0 { return Left() }
    if n == 1 { return Right() }
    return Node()
}

@inline(never) public func walk(_ n: Int) -> Int {
    let one = node(n)
    return one.visit(n)
}

@inline(never) public func tryWalk(_ n: Int) throws -> Int {
    let one = node(n)
    return try one.tryVisit(n)
}

@inline(never) public func sum(_ n: Int) -> Int {
    let one = node(n)
    return type(of: one).total(n)
}
