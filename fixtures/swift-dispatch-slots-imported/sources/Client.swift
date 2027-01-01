import Base

public struct W<T> { var t: T }
extension W: Q0 where T: Q0 { public func a() -> Int { t.a() } }
extension W: Q1 where T: Q1 { public func b() -> Int { t.b() } }
