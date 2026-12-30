// Built with library evolution: classes that another module can subclass and protocols
// with default implementations. Compiled and inspected, never run.
public struct Fault: Error { public init() {} }

public struct Token: ~Copyable {
    public var number: Int
    public init(number: Int) { self.number = number }
}

open class Engine {
    private var box = Token(number: 1)
    open var state: Int = 0

    public init() {}
    public init(seed: Int) { state = seed }
    public init(later: Int) async { state = later }

    open func start() -> Int { state }
    open func check() throws(Fault) { throw Fault() }
    open func startLater() async -> Int { state + 1 }
    open func failLater() async throws -> Int { throw Fault() }
    open func checkLater() async throws(Fault) { throw Fault() }
    open class func series() -> Int { 1 }
    open class func seriesLater() async -> Int { 2 }
    open var level: Int {
        get { state * 2 }
        set { state = newValue / 2 }
    }
    open var token: Token {
        _read { yield box }
        _modify { yield &box }
    }
    open var slow: Int {
        get async { state * 3 }
    }
    open subscript(index: Int) -> Int {
        get { state + index }
        set { state = newValue - index }
    }
}

public protocol Driver {
    associatedtype Gear = Int
    associatedtype Tag: Hashable = String

    init(flag: Bool)
    init()
    init(later: Int) async
    static func model() -> Int
    static func modelLater() async -> Int
    static var maker: String { get set }
    func drive() -> Int
    func check() throws(Fault)
    func driveLater() async -> Int
    func checkLater() async throws(Fault)
    var speed: Int { get set }
    var remote: Int { get async }
    var cargo: Token { get }
    subscript(index: Int) -> Int { get set }
    func gear() -> Gear?
    func tag() -> Tag?
}

extension Driver {
    public init() { self.init(flag: true) }
    public init(later: Int) async { self.init(flag: later > 0) }
    public static func model() -> Int { 11 }
    public static func modelLater() async -> Int { 12 }
    public static var maker: String {
        get { "standard" }
        set {}
    }
    public func drive() -> Int { 13 }
    public func check() throws(Fault) {}
    public func driveLater() async -> Int { 14 }
    public func checkLater() async throws(Fault) {}
    public var speed: Int {
        get { 15 }
        set {}
    }
    public var remote: Int {
        get async { 16 }
    }
    public var cargo: Token { Token(number: 17) }
    public subscript(index: Int) -> Int {
        get { index + 18 }
        set {}
    }
    public func gear() -> Gear? { nil }
    public func tag() -> Tag? { nil }
}

public protocol Sealed: AnyObject {
    func seal() -> Int
    var count: Int { get set }
}

extension Sealed {
    public func seal() -> Int { 19 }
}

// A conformance inside the module that declares the protocol.
public struct Cart: Driver {
    var held = 0
    public init(flag: Bool) { held = flag ? 1 : 0 }
    public func drive() -> Int { held }
    public var speed: Int {
        get { held }
        set { held = newValue }
    }
}
