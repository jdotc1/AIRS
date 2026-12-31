public struct Point: Sendable { public var x: Int; public var y: Double; public let tag: String }
public final class Node { var value: Int; init(value: Int) { self.value = value } }
public enum Failure: Error { case code(Int) }
public protocol Named { var name: String { get } }
extension Point: Named { public var name: String { tag } }

@inline(never) public func sink<T>(_ value: T) { print(value) }

public func values(_ p: Point, _ n: Int, _ d: Double, _ s: String) -> () -> Void { { sink(p); sink(n); sink(d); sink(s) } }
public func references(_ a: Node, _ b: Node) -> () -> Void { { sink(a.value + b.value) } }
public func weakly(_ node: Node) -> () -> Void { { [weak node] in sink(node?.value) } }
public func unowning(_ node: Node) -> () -> Int { { [unowned node] in node.value } }
public func unmanaged(_ node: Node) -> () -> Int { { [unowned(unsafe) node] in node.value } }
public func functions(_ f: @escaping (Int) -> Int, _ g: @escaping @Sendable () -> String, _ c: @convention(c) () -> Void) -> () -> Void {
  { sink(f(1)); sink(g()); c() }
}
public func existentials(_ a: Any, _ p: any Named, _ e: any Error, _ o: AnyObject, _ t: Any.Type) -> () -> Void {
  { sink(a); sink(p.name); sink(e); sink(o); sink(t) }
}
public func generic<T>(_ v: T, _ list: [T]) -> () -> Void { { sink(v); sink(list) } }
public func genericPair<A: Named, B: Hashable>(_ a: A, _ b: B, _ s: Set<B>) -> () -> Void { { sink(a.name); sink(b); sink(s) } }
public func boxed() -> [() -> Point] {
  var p = Point(x: 1, y: 2, tag: "a")
  return [{ p.x += 1; return p }, { p.y += 1; return p }]
}
public func boxedGeneric<T>(_ v: T) -> ((T) -> Void, () -> T) { var held = v; return ({ held = $0 }, { held }) }
public func boxedShared() -> () -> [Int] {
  var a = [1]; var s: String? = nil
  let add = { a.append(2); s = "x" }
  add()
  return { add(); sink(s); return a }
}
public func counter() -> () -> Int { var n = 0; return { n += 1; return n } }
public func throwing(_ e: Failure, _ body: @escaping () throws -> Int) -> () throws -> Int {
  { let r = try body(); if r > 0 { throw e }; return r }
}
public func asynchronous(_ p: Point, _ n: Int) -> @Sendable () async -> Int { { await Task.yield(); sink(p); return n } }
public func tasks(_ x: Int, _ p: Point) async -> Int {
  async let q = x + p.x
  let r = await withTaskGroup(of: Int.self) { g in
    g.addTask { x + p.x }
    var t = 0
    for await i in g { t += i }
    return t
  }
  Task { sink(p); sink(x) }
  Task.detached { sink(p.tag) }
  return await q + r
}
