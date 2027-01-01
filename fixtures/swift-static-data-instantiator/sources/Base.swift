public protocol Q0 { func a() -> Int }
public protocol Q1: Q0 { func b() -> Int }
public protocol F0 { func f() -> Int }
public protocol H { associatedtype A: F0; func h() -> Int }
