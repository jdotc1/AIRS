// Built with library evolution: the requirements have default implementations in the protocol descriptor.
public protocol Held {
    var v: [Int] { yielding borrow set }
}
extension Held {
    public var v: [Int] {
        yielding borrow { yield [1] }
        set {}
    }
    public func later() async -> Int { 1 }
}
open class Base {
    public var storage = [1]
    public init() {}
    open var v: [Int] {
        yielding borrow { yield storage }
        yielding mutate { yield &storage }
    }
    open func wait() async {}
}
