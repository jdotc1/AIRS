import Res
// Conformances whose base table a local helper with a cache gives.
public protocol P0: R { func a() -> Int }
public protocol P1: P0 { func b() -> Int }
public struct S1 { var v = Big() }
public struct S2 { var v = Big(); var w = 2 }
public struct S3 { var v = Big(); var w = "" }
extension S1: P1 { public func r() -> Int { 1 }; public func a() -> Int { 1 }; public func b() -> Int { 1 } }
extension S2: P1 { public func r() -> Int { 2 }; public func a() -> Int { 2 }; public func b() -> Int { 2 } }
extension S3: P1 { public func r() -> Int { 3 }; public func a() -> Int { 3 }; public func b() -> Int { 3 } }
