import Base

public struct W<T> { var t: T }
// A base protocol whose constraint is not conditional: the pattern holds its table.
public struct U<T> { var t: T }
extension W: Q0 where T: Q0 { public func a() -> Int { t.a() } }
extension W: Q1 where T: Q1 { public func b() -> Int { t.b() } }
extension U: Q0 { public func a() -> Int { 3 } }
extension U: Q1 where T: Q1 { public func b() -> Int { t.b() } }
public struct Leaf: F0 { public func f() -> Int { 4 } }
public struct V<T> { var t: T }
extension V: H where T: F0 { public typealias A = Leaf; public func h() -> Int { t.f() } }
