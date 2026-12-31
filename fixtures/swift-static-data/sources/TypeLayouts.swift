// Type layouts: generic structs, classes, tuples and enums with fields whose layout the compiler states in
// a constant, which code hands to the runtime when it builds the metadata of the type.

public struct S9 { var a: Int64; var b: Int8 }                  // plain data
public struct S6 { var a: Int16; var b: Int16; var c: Int16 }   // plain data
public struct SB { var a: Int; var b: Bool }                    // extra inhabitants
public struct SR { var o: AnyObject; var n: Int32 }             // not plain data, bitwise takable
public struct SW { weak var o: AnyObject?; var n: Int8 }        // not bitwise takable
public enum E3 { case a, b, c }
public struct G1<T> { var t: T; var x: S9; var y: S6; var i: Int; var o: AnyObject }
public struct G2<T> { var t: T; var x: SB; var y: SR; var w: SW; var e: E3; var f: () -> Void; var s: String }
public struct G0<T> { var t: T }
public struct G3<T> { var t: T; var x: S9 }
public enum Single<T> { case one(T) }
public enum Payload1<T> { case some(T), none, other }
public enum Payload3<T> { case a(T), b(S9), c(S6), d(SR), none }
public final class C<T> { var t: T?; var x: S9 = S9(a: 0, b: 0); var y: Int = 0; var z: SB? }
open class Base { public var q: Int = 0 }
public final class D<T>: Base { var t: [T] = []; var u: T? ; var x: S6 = S6(a: 0, b: 0, c: 0) }
public struct Tup2<T> { var p: (T, S9) }
public struct Tup3<T> { var p: (T, S6, SB) }
public struct Tup5<T> { var p: (T, S9, S6, Int, AnyObject) }
public struct Same<T> { var t: T; var a: Int; var b: Int; var c: Int; var d: Int; var e: Int8; var f: Int8 }
// A fixed field before a field whose metadata accessor takes a stack buffer.
public struct FixedFirst<T> { var f: (Int, Int8); var o: AnyObject; var t: T }

@inline(never) func sink<T>(_ t: T.Type) { print(MemoryLayout<T>.size, t) }
public func useAll() {
  sink(G1<Int>.self); sink(G2<Int8>.self); sink(G0<S9>.self); sink(G3<Int>.self)
  sink(Single<Int>.self); sink(Payload1<Int>.self); sink(Payload3<Int>.self)
  sink(C<Int>.self); sink(D<Int>.self)
  sink(Tup2<Int>.self); sink(Tup3<Int>.self); sink(Tup5<Int>.self); sink(Same<Int>.self); sink(FixedFirst<Int>.self)
}
