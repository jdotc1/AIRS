import Foundation

public struct Point: Hashable { public var x: Int; public var y: Double; public let tag: String }
public struct Pair<A, B> { public var first: A; public var second: B }
public struct Huge { var a, b, c, d: (Int, Int, Int, Int, Int, Int, Int, Int); var last: Int }
public struct Inner { var z = 5; weak var w: AnyObject?; lazy var lz: Int = 3 }
public struct Outer { var a: (Int, Int, Int, Int); var b: Inner }
public struct Resilient { var url: URL; var data: Data; var after: Int }
public class Base { var s = 1; final var f = 2; var o: String? = nil; weak var parent: Base? }
public final class Node: Base {
  var next: Node?; var value = Point(x: 1, y: 2, tag: "n"); lazy var cached: Int = 7
  var doubled: Double { get { value.y * 2 } set { value.y = newValue / 2 } }
  var readOnly: Int { value.x + 1 }
}
public struct Indexed {
  var store: [Int] = []
  subscript(i: Int) -> Int { get { store[i] } set { store[i] = newValue } }
  subscript(a: String, b: Point) -> String { a + b.tag }
  var mutatingOnly: Int { mutating get { store.count } set { store = [newValue] } }
}
public protocol Valued { associatedtype A; var v: A { get } }
public struct Held<T: Valued> {
  var t: T
  subscript(i: Int, s: String) -> T.A { t.v }
  var c: Int { get { 1 } nonmutating set {} }
}

@inline(never) public func sink<T>(_ value: T) { print(value) }

public func stored() {
  sink(\Point.x); sink(\Point.y); sink(\Outer.b.z); sink(\Outer.a.2); sink(\Huge.last); sink(\Resilient.after)
  sink(\Resilient.url.path); sink(\Node.value.y); sink(\Base.s); sink(\Base.f); sink(\Base.parent); sink(\Inner.w)
}
public func computed() {
  sink(\Node.doubled); sink(\Node.readOnly); sink(\Node.cached)
  sink(\Indexed.[3]); sink(\Indexed.["a", Point(x: 1, y: 1, tag: "t")])
}
public func subscripted(_ i: Int, _ k: String) { sink(\Indexed.[i]); sink(\[Int].[i]); sink(\[String: Int].[k]) }
public func chained() {
  sink(\Node.next?.value.x); sink(\Base.o!.count); sink(\Base.o?.count); sink(\[String: [Int]].["q"]?.first)
  sink(\(Int, String).1); sink(\Optional<Int>.self); sink(\String.self)
}
public func imported() { sink(\URL.absoluteString); sink(\[Int].count); sink(\[String: Int].["a"]); sink(\String.utf8.count) }
public func generic<T>(_: T.Type) -> WritableKeyPath<Pair<T, Int>, T> { \Pair<T, Int>.first }
public func genericPair<A, B>(_: A.Type, _: B.Type) -> WritableKeyPath<Pair<A, B>, B> { \Pair<A, B>.second }
public func required<T: Valued>(_: T.Type, _ i: Int, _ s: String) where T.A: Hashable {
  sink(\Held<T>.[i, s]); sink(\Held<T>.t.v); sink(\Held<T>.c)
}
public func hashedSubscript<K: Hashable>(_ k: K) { sink(\[K: Int].[k]) }
