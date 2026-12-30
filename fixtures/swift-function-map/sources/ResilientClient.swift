// Subclasses and conformances across the boundary of a module built with library
// evolution. Compiled and inspected, never run.
import Resilient

open class Turbo: Engine {
    private var extra = Token(number: 2)

    public override init() { super.init() }
    public override init(seed: Int) { super.init(seed: seed) }
    public override init(later: Int) async { await super.init(later: later) }

    override open var state: Int {
        get { super.state + 1 }
        set { super.state = newValue }
    }
    override open func start() -> Int { 21 }
    override open func check() throws(Fault) {}
    override open func startLater() async -> Int { 22 }
    override open func failLater() async throws -> Int { 23 }
    override open func checkLater() async throws(Fault) {}
    override open class func series() -> Int { 24 }
    override open class func seriesLater() async -> Int { 25 }
    override open var level: Int {
        get { 26 }
        set { extra.number = newValue }
    }
    override open var token: Token {
        _read { yield extra }
        _modify { yield &extra }
    }
    override open var slow: Int {
        get async { 27 }
    }
    override open subscript(index: Int) -> Int {
        get { index + 28 }
        set { extra.number = newValue - index }
    }
    open func boost() async -> Int { extra.number }
}

// A generic class whose superclass is resilient.
open class Stage<Value>: Engine {
    public var held: Value?

    public override init() { super.init() }

    override open func start() -> Int { 31 }
    override open func startLater() async -> Int { 32 }
    open func keep(_ value: Value) { held = value }
    open func give() async -> Value? { held }
}

public struct Lorry: Driver {
    var load = 0
    public init(flag: Bool) { load = flag ? 1 : 0 }
    public init() { load = 2 }
    public init(later: Int) async { load = later }
    public static func model() -> Int { 41 }
    public static func modelLater() async -> Int { 42 }
    public static var maker: String {
        get { "lorry" }
        set {}
    }
    public func drive() -> Int { 43 }
    public func check() throws(Fault) { throw Fault() }
    public func driveLater() async -> Int { 44 }
    public func checkLater() async throws(Fault) { throw Fault() }
    public var speed: Int {
        get { load }
        set { load = newValue }
    }
    public var remote: Int {
        get async { 45 }
    }
    public var cargo: Token { Token(number: load) }
    public subscript(index: Int) -> Int {
        get { load + index }
        set { load = newValue - index }
    }
    public func gear() -> Double? { 1.5 }
    public func tag() -> Int? { load }
}

// Takes every default.
public struct Trailer: Driver {
    public init(flag: Bool) {}
}

// A generic type that conforms to an imported protocol.
public struct Freight<Load: Hashable>: Driver {
    public var load: Load?
    public init(flag: Bool) {}
    public func driveLater() async -> Int { 46 }
    public func tag() -> Load? { load }
}

public final class Lock: Sealed {
    public var count = 0
    public init() {}
}
