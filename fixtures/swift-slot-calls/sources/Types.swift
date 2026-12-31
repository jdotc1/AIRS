// Value witness calls where the term is in hand but nothing in the function shows that it is type metadata.
// Compiled and read as data, never run.
import Resil

nonisolated(unsafe) var total = 0
@inline(never) func mark(_ x: Int) { total &+= x }

public protocol Tagged { func tag() -> Int; static func kind() -> Int }

// MARK: - (a) a type loaded from a symbol of another module

@_semantics("optimize.sil.specialize.generic.never")
@inline(never) private func copyString<T>(_ p: UnsafeMutablePointer<T>, _ q: UnsafeMutablePointer<T>) { q.pointee = p.pointee; mark(11) }
@_semantics("optimize.sil.specialize.generic.never")
@inline(never) private func copyInt<T>(_ p: UnsafeMutablePointer<T>, _ q: UnsafeMutablePointer<T>) { q.pointee = p.pointee; mark(12) }
@_semantics("optimize.sil.specialize.generic.never")
@inline(never) private func copyFixed<T>(_ p: UnsafeMutablePointer<T>, _ q: UnsafeMutablePointer<T>) { q.pointee = p.pointee; mark(13) }
@_semantics("optimize.sil.specialize.generic.never")
@inline(never) private func copyOpaque<T>(_ p: UnsafeMutablePointer<T>, _ q: UnsafeMutablePointer<T>) { q.pointee = p.pointee; mark(14) }
public func passString(_ p: UnsafeMutablePointer<String>, _ q: UnsafeMutablePointer<String>) { copyString(p, q) }
public func passInt(_ p: UnsafeMutablePointer<Int>, _ q: UnsafeMutablePointer<Int>) { copyInt(p, q) }
public func passFixed(_ p: UnsafeMutablePointer<Fixed>, _ q: UnsafeMutablePointer<Fixed>) { copyFixed(p, q) }
public func passOpaque(_ p: UnsafeMutablePointer<Opaque>, _ q: UnsafeMutablePointer<Opaque>) { copyOpaque(p, q) }
public func opaqueHere(_ p: UnsafeMutablePointer<Opaque>, _ q: UnsafeMutablePointer<Opaque>) { q.pointee = p.pointee; mark(15) }
public func anyDrop(_ p: UnsafeMutablePointer<Any>, _ a: Any) { p.pointee = a; mark(16) }

// MARK: - (b) a generic argument read from the class metadata of self

public final class FinalBox<T> {
    public init() {}
    @inline(never) public func finalMove(_ p: UnsafeMutablePointer<T>, _ q: UnsafeMutablePointer<T>) { q.pointee = p.pointee; mark(21) }
}
open class OpenBox<T> {
    public init() {}
    @inline(never) open func virtualMove(_ p: UnsafeMutablePointer<T>, _ q: UnsafeMutablePointer<T>) { p.pointee = q.pointee; mark(27) }
    @inline(never) public final func openMove(_ p: UnsafeMutablePointer<T>, _ q: UnsafeMutablePointer<T>) { q.pointee = p.pointee; mark(22) }
}
public class Sub<T>: OpenBox<T> {
    @inline(never) public final func subMove(_ p: UnsafeMutablePointer<T>, _ q: UnsafeMutablePointer<T>) { q.pointee = p.pointee; mark(23) }
}
public final class FromResilient<T>: ResilientBase {
    @inline(never) public func resilientMove(_ p: UnsafeMutablePointer<T>, _ q: UnsafeMutablePointer<T>) { q.pointee = p.pointee; mark(24) }
}
public final class FromResilientGeneric<T>: GenericBase<T> {
    @inline(never) public func resilientGenericMove(_ p: UnsafeMutablePointer<T>, _ q: UnsafeMutablePointer<T>) { q.pointee = p.pointee; mark(25) }
}
public final class TwoBox<A, B> {
    public init() {}
    @inline(never) public func secondMove(_ p: UnsafeMutablePointer<B>, _ q: UnsafeMutablePointer<B>) { q.pointee = p.pointee; mark(26) }
}

// MARK: - (c) a generic argument read out of a closure's context

public func closurePointers<T>(_ p: UnsafeMutablePointer<T>, _ q: UnsafeMutablePointer<T>) -> () -> Void {
    { q.pointee = p.pointee; mark(31) }
}
public func closureValue<T>(_ x: T, _ q: UnsafeMutablePointer<T>) -> () -> Void {
    { q.pointee = x; mark(32) }
}
@_semantics("optimize.sil.specialize.generic.never")
@inline(never) private func take<T>(_ x: T, _ q: UnsafeMutablePointer<T>) { q.pointee = x; mark(33) }
public func closureForward<T>(_ x: T) -> (UnsafeMutablePointer<T>) -> Void {
    let f: (T, UnsafeMutablePointer<T>) -> Void = take
    return { f(x, $0) }
}

// MARK: - (d) a generic struct's argument passed on to an internal function

@_semantics("optimize.sil.specialize.generic.never")
@inline(never) private func moveOn<T>(_ p: UnsafeMutablePointer<T>, _ q: UnsafeMutablePointer<T>) { q.pointee = p.pointee; mark(41) }
public struct Wrap<T> {
    var a: T
    public func passOn(_ p: UnsafeMutablePointer<T>, _ q: UnsafeMutablePointer<T>) { moveOn(p, q); mark(42) }
    public func here(_ p: UnsafeMutablePointer<T>, _ q: UnsafeMutablePointer<T>) { q.pointee = p.pointee; mark(43) }
}
public func wrapPointer<T>(_ w: UnsafeMutablePointer<Wrap<T>>, _ out: UnsafeMutablePointer<Wrap<T>>) { out.pointee = w.pointee; mark(44) }

// MARK: - (e) words at the same place that are not a type

public final class ProtoBox<T: Tagged> {
    public init() {}
    @inline(never) public func protoCall(_ p: UnsafeMutablePointer<T>, _ q: UnsafeMutablePointer<T>) { mark(p.pointee.tag()); mark(T.kind()); q.pointee = p.pointee }
}
public final class CountBox<let N: Int, T> {
    public init() {}
    @inline(never) public func countMove(_ p: UnsafeMutablePointer<T>, _ q: UnsafeMutablePointer<T>) { mark(N); q.pointee = p.pointee }
}
public final class PackBox<each E> {
    public init() {}
    @inline(never) public func packSizes() { repeat mark(MemoryLayout<each E>.stride) }
    @inline(never) public func packMove<T>(_ p: UnsafeMutablePointer<(repeat each E)>, _ t: T) { let v = p.pointee; repeat mark(MemoryLayout.size(ofValue: each v)) }
}
public func existentialCall(_ a: any Tagged, _ k: any Tagged.Type) { mark(a.tag()); mark(k.kind()) }
