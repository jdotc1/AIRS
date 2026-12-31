// Where the table, the witness and the metadata of a value witness call come from. One function for each
// shape, private and public ones. Compiled and read as data, never run.
import Foundation

nonisolated(unsafe) var total = 0
nonisolated(unsafe) var seed = 3
@inline(never) func poke() { total &+= seed }

@_semantics("optimize.sil.specialize.generic.never")
@inline(never) func change<T>(_ value: inout T, _ other: T) { value = other; poke() }
@_semantics("optimize.sil.specialize.generic.never")
@inline(never) func use<T>(_ value: T) { poke() }

// MARK: - argument

public struct Box<T> {
    var value: T
    var extra: T?
}
public func boxCopy<T>(_ box: Box<T>, _ out: UnsafeMutablePointer<T>) { out.initialize(to: box.value); poke(); out.initialize(to: box.value) }
public func boxWrite<T>(_ box: inout Box<T>, _ value: T) { box.value = value; box.extra = value }
@_semantics("optimize.sil.specialize.generic.never")
@inline(never) private func boxPrivate<T>(_ box: Box<T>) -> (T, T) { poke(); return (box.value, box.value) }
public func boxCaller<T>(_ value: T, _ out: UnsafeMutablePointer<(T, T)>) { out.initialize(to: boxPrivate(Box(value: value, extra: nil))) }

public func anyCopy(_ a: Any, _ out: UnsafeMutablePointer<Any>) { out.initialize(to: a); poke(); (out + 1).initialize(to: a) }
public func anyAssign(_ a: inout Any, _ b: Any) { a = b }
public func anyPair(_ a: [Any], _ out: UnsafeMutablePointer<Any>) { for item in a { out.initialize(to: item); poke() } }
public func errorCopy(_ e: any Error, _ out: UnsafeMutablePointer<any Error>) { out.initialize(to: e) }

public protocol Shape { var sides: Int { get }; func grown() -> Self }
public func existentialOpen(_ a: any Shape, _ out: UnsafeMutablePointer<any Shape>) { var b = a; poke(); out.initialize(to: b); b = a; (out + 1).initialize(to: b) }
public func boundMany<T: Shape>(_ x: T, _ out: UnsafeMutablePointer<T>) { let y = x.grown(); out.initialize(to: y); poke(); (out + 1).initialize(to: y.grown()) }
public func arrayItems<T>(_ items: [T], _ out: UnsafeMutablePointer<T>) { for item in items { out.initialize(to: item); poke() } }
public func typeField<T>(_ pair: (kind: T.Type, raw: UnsafeMutablePointer<T>)) { pair.raw.initialize(to: pair.raw.pointee); poke() }

// MARK: - closure

nonisolated(unsafe) var sink: () -> Void = {}
public func capture<T>(_ x: T) -> () -> T { { x } }
public func captureTwo<T, U>(_ x: T, _ y: U, _ out: UnsafeMutablePointer<T>) -> () -> U { { out.initialize(to: x); return y } }
public func captureVar<T>(_ x: T, _ y: T) -> (T) -> T {
    var held = x
    return { next in let old = held; held = next; return old }
}
public func captureRun<T>(_ x: T, _ out: UnsafeMutablePointer<T>) { sink = { out.initialize(to: x); poke() } }
@_semantics("optimize.sil.specialize.generic.never")
@inline(never) private func applyTwice<T>(_ make: () -> T, _ out: UnsafeMutablePointer<T>) { let v = make(); out.initialize(to: v); poke(); (out + 1).initialize(to: v) }
public func closureCaller<T>(_ x: T, _ out: UnsafeMutablePointer<T>) { applyTwice({ x }, out) }
public func transform<T>(_ x: T, _ body: (T) -> T, _ out: UnsafeMutablePointer<T>) { var v = x; v = body(v); v = body(v); out.initialize(to: v) }
public func forwarder<T>(_ x: T) -> () -> Void { let f: (T) -> Void = use; return { f(x) } }
private func privateCapture<T>(_ x: T) -> () -> T { { poke(); return x } }
public func privateCaptureCaller<T>(_ x: T, _ out: UnsafeMutablePointer<T>) { let f = privateCapture(x); out.initialize(to: f()) }

// MARK: - global

public struct Pair<A, B> { public var a: A; public var b: B }
nonisolated(unsafe) var anySlot: Any = 1
nonisolated(unsafe) var closureSlot: (Any) -> Any = { $0 }
nonisolated(unsafe) var typedSlot: Pair<Date, URL>? = nil
nonisolated(unsafe) var listSlot: [Pair<UUID, Date>] = []
nonisolated(unsafe) let lazyPair = Pair(a: Date(), b: [UUID()])

public func globalRead(_ out: UnsafeMutablePointer<Any>) { out.initialize(to: anySlot); poke(); (out + 1).initialize(to: anySlot) }
public func globalWrite(_ a: Any) { anySlot = a }
public func globalClosure(_ a: Any, _ out: UnsafeMutablePointer<Any>) { out.initialize(to: closureSlot(a)) }
public func cachedCopy(_ out: UnsafeMutablePointer<Pair<Date, URL>>) { if let v = typedSlot { out.initialize(to: v); poke(); (out + 1).initialize(to: v) } }
public func cachedWrite(_ d: Date, _ u: URL) { typedSlot = Pair(a: d, b: u) }
public func cachedList(_ out: UnsafeMutablePointer<Pair<UUID, Date>>) { for v in listSlot { out.initialize(to: v); poke() } }
public func lazyRead(_ out: UnsafeMutablePointer<Pair<Date, [UUID]>>) { out.initialize(to: lazyPair); poke(); (out + 1).initialize(to: lazyPair) }
private func privateGlobal(_ out: UnsafeMutablePointer<Date>) { if let v = typedSlot { out.initialize(to: v.a) } }
public func privateGlobalCaller(_ out: UnsafeMutablePointer<Date>) { privateGlobal(out) }

// A metatype and an existential kept in globals, opened where the witness is called.
public struct Spot: Shape { public var day = Date(); public var link: URL? = nil; public var sides: Int { 4 }; public func grown() -> Spot { self } }
nonisolated(unsafe) var kindSlot: any Shape.Type = Spot.self
nonisolated(unsafe) var shapeSlot: any Shape = Spot()
public func setSlots(_ a: any Shape) { shapeSlot = a; kindSlot = type(of: a) }
@inline(__always) private func move<T>(_ kind: T.Type, _ raw: UnsafeMutableRawPointer) {
    let p = raw.assumingMemoryBound(to: T.self); (p + 1).initialize(to: p.pointee); poke(); (p + 2).initialize(to: p.pointee)
}
public func globalKind(_ raw: UnsafeMutableRawPointer) { move(kindSlot, raw) }
@inline(__always) private func put<T: Shape>(_ x: T, _ raw: UnsafeMutableRawPointer) {
    let y = x.grown(); raw.assumingMemoryBound(to: T.self).initialize(to: y); poke()
}
public func globalShape(_ raw: UnsafeMutableRawPointer) { put(shapeSlot, raw) }

// MARK: - returned

public protocol Source { associatedtype Item; func take() -> Item; var spare: Item { get } }
public func associated<S: Source>(_ s: S, _ out: UnsafeMutablePointer<S.Item>) { let v = s.take(); out.initialize(to: v); poke(); (out + 1).initialize(to: v) }
public func associatedSpare<S: Source>(_ s: S, _ out: UnsafeMutablePointer<S.Item>) { var v = s.spare; change(&v, s.take()); out.initialize(to: v) }
public func elements<C: Collection>(_ c: C, _ out: UnsafeMutablePointer<C.Element>) { for item in c { out.initialize(to: item); poke() } }
public func generic<T>(_ x: T, _ out: UnsafeMutablePointer<Pair<T, T>>) { let p = Pair(a: x, b: x); out.initialize(to: p); poke(); (out + 1).initialize(to: p) }
public func optionalOf<T>(_ x: T?, _ out: UnsafeMutablePointer<T?>) { var v = x; change(&v, x); out.initialize(to: v) }
public func tupleOf<T, U>(_ x: T, _ y: U, _ out: UnsafeMutablePointer<(T, U)>) { var v = (x, y); change(&v, (x, y)); out.initialize(to: v) }
public func arrayOf<T>(_ x: T, _ out: UnsafeMutablePointer<[T]?>) { var v: [T]? = [x]; change(&v, nil); out.initialize(to: v) }
public func functionOf<T>(_ f: @escaping (T) -> T, _ out: UnsafeMutablePointer<(T) -> T>) { var v = f; change(&v, f); out.initialize(to: v) }
public func boxed<T>(_ x: T, _ y: T) -> (() -> T, (T) -> Void) {
    var held = x
    change(&held, y)
    return ({ held }, { held = $0 })
}
@_semantics("optimize.sil.specialize.generic.never")
@inline(never) private func makeKind<T>(_ x: T) -> Any.Type { T.self }
public func returnedKind<T>(_ x: T, _ out: UnsafeMutableRawPointer) {
    let p = Pair(a: x, b: 1)
    var v = p
    change(&v, p)
    out.assumingMemoryBound(to: Pair<T, Int>.self).initialize(to: v)
}
public func outlinedEnum<T>(_ r: Result<T, any Error>, _ out: UnsafeMutablePointer<Result<T, any Error>>) { out.initialize(to: r); poke(); (out + 1).initialize(to: r) }
public func foreignReturned(_ out: UnsafeMutablePointer<ClosedRange<Date>>, _ d: Date) { let r = d...d; out.initialize(to: r); poke(); (out + 1).initialize(to: r) }

// MARK: - context

@_semantics("optimize.sil.specialize.generic.never")
@inline(never) private func pause<T>(_ x: T) async -> T { await Task.yield(); return x }
public func later<T: Sendable>(_ x: T, _ out: UnsafeMutablePointer<T>) async { let a = await pause(x); out.initialize(to: a); await Task.yield(); (out + 1).initialize(to: a) }
public func laterTwo<T: Sendable, U: Sendable>(_ x: T, _ y: U) async -> (U, T) { await Task.yield(); let a = await pause(x); let b = await pause(y); return (b, a) }
public func laterDate(_ d: Date, _ u: URL) async -> (Date, URL) { await Task.yield(); return (d, u) }

public final class Tank<T> {
    var stored: T
    var spare: T?
    public init(_ x: T) { stored = x }
    public func read(_ out: UnsafeMutablePointer<T>) { out.initialize(to: stored); poke(); (out + 1).initialize(to: stored) }
    public func write(_ x: T) { stored = x; spare = x }
    public var current: T {
        _read { yield stored; poke() }
        _modify { var copy = stored; yield &copy; poke(); stored = copy }
    }
    private func secret() -> T { poke(); return stored }
    public func reveal(_ out: UnsafeMutablePointer<T>) { out.initialize(to: secret()) }
}
public func coroutine<T>(_ tank: Tank<T>, _ x: T, _ out: UnsafeMutablePointer<T>) { change(&tank.current, x); out.initialize(to: tank.current) }
public struct Ring<T> {
    var items: [T]
    var first: T
    public subscript(_ i: Int) -> T {
        _read { yield items[i]; poke() }
        _modify { var copy = first; yield &copy; poke(); first = copy }
    }
}
public func ringUse<T>(_ ring: inout Ring<T>, _ x: T, _ out: UnsafeMutablePointer<T>) { change(&ring[0], x); out.initialize(to: ring[0]) }
public struct Named { public var day: Date; public var link: URL }
public func keyRead<T>(_ path: KeyPath<T, T>, _ x: T, _ out: UnsafeMutablePointer<T>) { var v = x[keyPath: path]; change(&v, x); out.initialize(to: v) }
public func keyMake<T>(_ x: Box<T>, _ out: UnsafeMutablePointer<T>) { let path: KeyPath<Box<T>, T> = \Box<T>.value; out.initialize(to: x[keyPath: path]) }
public func keyNamed(_ n: Named, _ path: KeyPath<Named, Date>, _ out: UnsafeMutablePointer<Date>) { out.initialize(to: n[keyPath: path]) }
