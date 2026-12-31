// Owned fixture: the forms of extended existential type shapes and the names that lead to
// Objective-C protocol references. Compiled and inspected, never run.
import Foundation

public protocol One<A> { associatedtype A }
public protocol Two<A, B> { associatedtype A; associatedtype B }
public protocol Bound<A>: AnyObject { associatedtype A }
public protocol Keyed<A> { associatedtype A: Hashable }
public protocol Lax<A>: ~Copyable { associatedtype A }
public protocol Plain {}
public class Base {}
public class Box<T> {}
protocol Inner<A> { associatedtype A }
private protocol Hidden<A> { associatedtype A }
@objc public protocol Obj { @objc optional func ping() }
@objc private protocol HiddenObj {}

// Public protocols give shapes with a uniquing cache.
public struct Holder {
  var one: (any One<Int>)?
  var two: (any Two<Int, String>)?
  var nested: (any One<any One<Int>>)?
  var array: [any One<[any Two<Int, any One<String>>]>] = []
  var bound: (any Bound<Int>)?
  var sendable: (any One<Int> & Sendable)?
  var boundSendable: (any Bound<Int> & Sendable)?
  var meta: (any One<Int>.Type)?
  var metameta: (any One<Int>.Type.Type)?
  var metaSendable: (any (One<Int> & Sendable).Type)?
  var keyed: (any Keyed<Int>)?
  var lax: (any Lax<Int> & ~Copyable).Type?
  var withPlain: (any One<Int> & Plain)?
  var withClass: (any Base & One<Int>)?
  var withGenericClass: (any Box<Int> & One<String>)?
  var withAnyObject: (any AnyObject & One<Int>)?
  var withObj: (any Obj & One<Int>)?
  var withNSCopying: (any NSCopying & One<Int>)?
  var obj: (any Obj)?
  var objs: [any Obj] = []
  var objSendable: (any Obj & Sendable)?
  var objPlain: (any Obj & Plain)?
  var objMeta: (any Obj.Type)?
  var objBox: Box<any Obj>?
  var nsc: (any NSCopying)?
  var nscBox: [any NSCopying] = []
  var two2: (any Obj & NSCopying)?
  var protoObj: Box<Obj>?
}

// Internal and private protocols give unique shapes.
struct InnerHolder {
  var inner: (any Inner<Int>)?
  var inners: [any Inner<String>] = []
}
private struct HiddenHolder {
  var hidden: (any Hidden<Int>)?
  var hiddenObj: (any HiddenObj)?
}

// Arguments that depend on the generic context.
public struct Generic<T: Hashable> {
  var one: (any One<T>)?
  var keyed: (any Keyed<T>)?
  var two: (any Two<T, [T]>)?
  var same: (any Two<T, T>)?
}

// The same types as arguments of code.
@inline(never) public func sink<T>(_ t: T.Type) { print(MemoryLayout<T>.size, t) }

public func use<T: Hashable>(_ t: T.Type) {
  sink([any One<T>].self)
  sink([any One<Int>].self)
  sink([any Two<Int, String>].self)
  sink([any Bound<Int> & Sendable].self)
  sink([any One<Int>.Type].self)
  sink([any Inner<Int>].self)
  sink([any Hidden<Int>].self)
  sink([any Obj].self)
  sink([any HiddenObj].self)
  sink([any NSCopying].self)
  sink(Box<any Obj & One<Int>>.self)
  sink((any One<Int>).self)
  sink((any One<Int>.Type).self)
  sink(HiddenHolder.self)
  sink(InnerHolder.self)
  sink(Generic<T>.self)
}

public func capture(_ a: any One<Int>, _ b: any Obj, _ c: [any Two<Int, Int>]) -> () -> Void {
  { print(a, b, c) }
}

// Inverse-only existentials (no shape came out of them), and an associated conformance name.
public protocol NCPlain: ~Copyable {}
public struct NoArguments {
  var nc: (any ~Copyable).Type?
  var ncPlain: (any NCPlain & ~Copyable).Type?
  var ncValue: (any ~Copyable.Type)?
}
public struct Element<T>: Plain {}
public protocol HasElement { associatedtype E: Plain }
public struct Container<T>: HasElement { public typealias E = Element<T> }

// A protocol of another image, and a requirement in the generalization signature.
public class HashBox<T: Hashable> {}
public struct Imported {
  var sequence: (any Sequence<Int>)?
  var hashBox: (any HashBox<Int> & One<String>)?
}
