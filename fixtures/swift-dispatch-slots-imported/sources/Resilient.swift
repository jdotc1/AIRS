import Lib

public struct Leaf: F0 { public func f() -> Int { 4 } }
public struct W<T> { var t: T }
extension W: Q0 where T: Q0 { public func a() -> Int { t.a() } }
extension W: Q1 where T: Q1 { public func b() -> Int { t.b() } }
public struct V<T> { var t: T }
extension V: H where T: F0 { public typealias A = Leaf; public func h() -> Int { t.f() } }
