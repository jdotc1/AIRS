nonisolated(unsafe) private var sink = 0
@inline(never) public func record(_ value: Int) { sink &+= value }

public final class Ref { public var n = 0; public init() {} }

public struct OneRef { public var a: Ref; public var n: Int }
public struct ManyRefs { public var a: Ref; public var b: String; public var c: [Int]; public var d: Ref? }
public struct Large { public var a: (Int, Int, Int, Int); public var r: Ref; public var s: String }
public struct Small { public var flag: Bool; public var byte: UInt8 }
public struct Plain { public var x: Int; public var y: Int }
public struct PlainToo { public var x: Int; public var y: Int }
public struct Word { public var x: Int }
public struct Empty {}
public struct Weak { public weak var r: Ref? }
public enum Flags { case a, b, c }
public enum Single { case some(Ref), none, other }
public enum Multi { case ref(Ref), text(String), number(Int), pair(Ref, Ref), nothing }
public enum Trivial { case int(Int), double(Double), nothing }
public indirect enum Tree { case leaf, node(Tree, Int, Tree) }
public struct Generic<T> { public var value: T; public var count: Int }
public enum Either<L, R> { case left(L), right(R) }
public struct Fixed<T: AnyObject> { public var value: T }
public struct Unique: ~Copyable { public var r: Ref; public var n: Int; deinit { record(n) } }
public struct UniquePlain: ~Copyable { public var n: Int }
public enum UniqueEnum: ~Copyable { case one(Ref), two }

@inline(never) public func erase<T>(_ value: T) -> Any { value }
@inline(never) public func describe(_ values: [Any]) -> Int { values.count }
@inline(never) public func size<T: ~Copyable>(_ type: T.Type) -> Int { MemoryLayout<T>.stride }

public func exercise(_ r: Ref, _ s: String) -> Int {
    let one = OneRef(a: r, n: 1)
    let many = ManyRefs(a: r, b: s, c: [1], d: nil)
    let large = Large(a: (1, 2, 3, 4), r: r, s: s)
    let values: [Any] = [
        erase(one), erase(many), erase(large), erase(Small(flag: true, byte: 2)), erase(Plain(x: 1, y: 2)),
        erase(PlainToo(x: 1, y: 2)), erase(Word(x: 1)), erase(Empty()), erase(Weak(r: r)), erase(Flags.b),
        erase(Single.some(r)), erase(Multi.pair(r, r)), erase(Trivial.int(1)), erase(Tree.node(.leaf, 1, .leaf)),
        erase(Generic(value: s, count: 1)), erase(Generic(value: 1, count: 1)), erase(Either<Ref, String>.left(r)),
        erase(Fixed(value: r)), erase((r, s)), erase((1, 2)), erase({ (x: Int) in x &+ r.n }),
        erase([one]), erase(Optional(many)), erase(r as AnyObject),
    ]
    let unique = Unique(r: r, n: 3)
    record(size(Unique.self) &+ size(UniquePlain.self) &+ size(UniqueEnum.self) &+ unique.n)
    return describe(values)
}
