// The module of the linked image that is built with library evolution.
// Compiled and inspected, never run.
open class Base {
    public init() {}
    open func run() -> Int { 1 }
    open func rest() {}
    open func runLater() async -> Int { 2 }
    open var level: Int {
        get { 3 }
        set {}
    }
}

public protocol Plan {
    associatedtype Item: Equatable = Int
    func one() -> Int
    func two() -> Int
    func three() async -> Int
    var four: Int { get set }
    var five: Int { get async }
    static func six() -> Int
    func item() -> Item?
}

extension Plan {
    public func two() -> Int { 4 }
    public func three() async -> Int { 5 }
    public var four: Int {
        get { 6 }
        set {}
    }
    public var five: Int {
        get async { 7 }
    }
    public func item() -> Item? { nil }
}
