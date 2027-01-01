// A library built with library evolution: a class of another image that inherits from one of these has no
// static metadata.
open class Resilient {
    public var base: Int = 1
    public init() {}
    open func read() -> Int { base }
}
