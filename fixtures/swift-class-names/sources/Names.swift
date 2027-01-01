import Foundation

private class Twin { func first() -> Int { 1 } }
private class Outer {
    class Middle { func run() -> Int { 2 } }
    private class Hidden { func run() -> Int { 3 } }
    var hidden: AnyObject { Hidden() }
}
public class Open {
    private class Inner { func run() -> Int { 4 } }
    public var inner: AnyObject { Inner() }
    public func method(_ x: [Int], _ s: String?) -> AnyObject {
        class InMethod { func run() -> Int { 5 } }
        return InMethod()
    }
}
public func plain(_ x: Int) -> AnyObject {
    class InFunction { func run() -> Int { 6 } }
    return InFunction()
}
public func closured() -> AnyObject {
    let make: () -> AnyObject = {
        class InClosure { func run() -> Int { 7 } }
        return InClosure()
    }
    return make()
}
@objc(ChosenName) public class Renamed: NSObject { public func run() -> Int { 8 } }
public class Cocoa: NSObject { public func run() -> Int { 9 } }
public class Box<T> { public var value: T; public init(_ v: T) { value = v } }
public final class IntBox: Box<Int> {}
public func makeFirst() -> [AnyObject] { [Twin(), Outer(), Outer.Middle(), Outer().hidden, Box(1), IntBox(2), Renamed(), Cocoa()] }
public struct Holder {
    public init(_ f: Double) { class InInit { func r() -> Int { 1 } }; self.o = InInit() }
    public var o: AnyObject
    public var computed: AnyObject { class InGetter { func r() -> Int { 2 } }; return InGetter() }
    public static func st(a: (Int, String), b: inout Bool) throws -> AnyObject { class InStatic { func r() -> Int { 3 } }; return InStatic() }
    public static var sv: AnyObject { class InStaticVar { }; return InStaticVar() }
    public subscript(i: Int) -> AnyObject { class InSubscript {}; return InSubscript() }
    public func two() -> [AnyObject] { class A { class Nest {} }; do { class A {}; return [A()] } ; }
    public func op(_ x: Holder.Type, _ y: ((Int) -> Void)?, _ z: [String: Float]) -> AnyObject { class InOp {}; return InOp() }
    public func many(_ a: Int...) async -> AnyObject { class InAsync {}; return InAsync() }
}
public enum E { case a; public func f(_ e: E, _ g: Foundation.Data) -> AnyObject { class InEnum {}; return InEnum() } }
public class K { public init() { class InK {}; _ = InK() }; deinit { class InDeinit {}; _ = InDeinit() } }
public func oper() -> AnyObject { struct S { class InStruct {} }; return S.InStruct() }
extension Int { public func ext2() -> AnyObject { class Y {}; return Y() } }
extension Holder { private class InExt {}; public func mk() -> AnyObject { InExt() } }
public func lazyg() -> AnyObject { let c = { () -> AnyObject in let d = { () -> AnyObject in class Deep {}; return Deep() }; return d() }; return c() }
private func secret() -> AnyObject { class InSecret {}; return InSecret() }
public func useSecret() -> AnyObject { secret() }
private struct Shell {
    public class Shown { func run() -> Int { 11 } }
    private class Kept { func run() -> Int { 12 } }
    var held: [AnyObject] { [Shown(), Kept()] }
}
public func shelled() -> [AnyObject] { Shell().held }
