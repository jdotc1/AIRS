// Classes, types, protocols and conformances whose tables name functions.
// Built three ways (unoptimized, optimized, arm64e). Compiled and inspected, never run.
import Foundation

public struct Fault: Error { public init() {} }

public struct Token: ~Copyable {
    public var number: Int
    public init(number: Int) { self.number = number }
}

// MARK: class hierarchy, three levels

open class Shape {
    private var box = Token(number: 1)
    open var stored: Int = 0

    public init() {}
    public init(seed: Int) { stored = seed }
    public init(later: Int) async { stored = later }

    open func plain() -> Int { stored }
    open func fail() throws { throw Fault() }
    open func strict() throws(Fault) { throw Fault() }
    open func later() async -> Int { stored + 1 }
    open func failLater() async throws -> Int { throw Fault() }
    open func strictLater() async throws(Fault) { throw Fault() }

    open class func kindCode() -> Int { 1 }
    open class func kindLater() async -> Int { 2 }
    open class var label: String { "shape" }

    open var computed: Int {
        get { stored * 2 }
        set { stored = newValue / 2 }
    }
    open var token: Token {
        _read { yield box }
        _modify { yield &box }
    }
    open var slow: Int {
        get async { stored * 3 }
    }
    open subscript(index: Int) -> Int {
        get { stored + index }
        set { stored = newValue - index }
    }

    @objc open func tapped() {}
    public dynamic func replaceable() -> Int { 3 }
    @objc public dynamic func messaged() -> Int { 4 }
}

open class Square: Shape {
    private var side = Token(number: 2)

    public override init() { super.init() }
    public override init(seed: Int) { super.init(seed: seed) }
    public override init(later: Int) async { await super.init(later: later) }

    override open var stored: Int {
        get { super.stored + 1 }
        set { super.stored = newValue }
    }
    override open func plain() -> Int { stored + 10 }
    override open func fail() throws {}
    override open func strict() throws(Fault) {}
    override open func later() async -> Int { 11 }
    override open func failLater() async throws -> Int { 12 }
    override open func strictLater() async throws(Fault) {}
    override open class func kindCode() -> Int { 13 }
    override open class func kindLater() async -> Int { 14 }
    override open class var label: String { "square" }
    override open var computed: Int {
        get { 15 }
        set { side.number = newValue }
    }
    override open var token: Token {
        _read { yield side }
        _modify { yield &side }
    }
    override open var slow: Int {
        get async { 16 }
    }
    override open subscript(index: Int) -> Int {
        get { index + 17 }
        set { side.number = newValue + index }
    }
    @objc override open func tapped() { side.number += 1 }

    // Methods of its own, so that this class has both a method table and overrides.
    open func area() -> Int { side.number * side.number }
    open func grow() async { side.number += 1 }
    open var edge: Int {
        get { side.number }
        set { side.number = newValue }
    }
}

open class Tile: Square {
    private var mark = Token(number: 3)

    public override init() { super.init() }

    override open var stored: Int {
        get { 21 }
        set { super.stored = newValue + 1 }
    }
    override open func plain() -> Int { 22 }
    override open func fail() throws { throw Fault() }
    override open func strict() throws(Fault) { throw Fault() }
    override open func later() async -> Int { 23 }
    override open func failLater() async throws -> Int { 24 }
    override open func strictLater() async throws(Fault) { throw Fault() }
    override open class func kindCode() -> Int { 25 }
    override open class func kindLater() async -> Int { 26 }
    override open class var label: String { "tile" }
    override open var computed: Int {
        get { 27 }
        set { mark.number = newValue }
    }
    override open var token: Token {
        _read { yield mark }
        _modify { yield &mark }
    }
    override open var slow: Int {
        get async { 28 }
    }
    override open subscript(index: Int) -> Int {
        get { index + 29 }
        set { mark.number = newValue - index }
    }
    override open func area() -> Int { mark.number }
    override open func grow() async { mark.number += 2 }
    override open var edge: Int {
        get { 30 }
        set { mark.number = newValue }
    }
    open func glaze() -> Int { mark.number + 31 }
}

// Overrides only: no method table of its own.
open class Panel: Shape {
    override open func plain() -> Int { 41 }
    override open func later() async -> Int { 42 }
}

// MARK: generic classes

open class Holder<Value> {
    public var held: Value
    public init(_ value: Value) { held = value }
    open func peek() -> Value { held }
    open func swap(_ value: Value) -> Value {
        defer { held = value }
        return held
    }
    open func fetch() async -> Value { held }
}

open class Crate<Value>: Holder<Value> {
    public override init(_ value: Value) { super.init(value) }
    override open func peek() -> Value { held }
    override open func fetch() async -> Value { held }
    open func count() -> Int { 1 }
}

public final class Seal {
    public var number = 0
    public init() {}
    public func press() -> Int { number + 1 }
    public func pressLater() async -> Int { number + 2 }
}

public actor Ledger {
    var total = 0
    public init() {}
    public func add(_ amount: Int) { total += amount }
    public func report() async -> Int { total }
    public nonisolated func title() -> String { "ledger" }
}

// Methods that the module never calls through the table, and equal bodies.
private class Meter {
    func unused() -> Int { 51 }
    func read() -> Int { 52 }
    func same1() -> [Int] { [1, 2, 3, 4, 5, 6] }
    func same2() -> [Int] { [1, 2, 3, 4, 5, 6] }
}

private class FineMeter: Meter {
    override func unused() -> Int { 53 }
    override func read() -> Int { 54 }
}

@inline(never) private func pick(_ fine: Bool) -> Meter { fine ? FineMeter() : Meter() }

public func measure(_ fine: Bool) -> Int {
    let meter = pick(fine)
    return meter.read() + meter.same1().count + meter.same2().count
}

// MARK: types whose metadata needs a completion function

public struct Stamped {
    public var moment: Date
    public var zone: Int
}

public enum Booking {
    case open
    case at(Date)
    case between(Date, Date)
}

public final class Journal {
    public var opened: Date = Date()
    public init() {}
}

public func foreignType() -> Any.Type { CFMutableString.self }

// MARK: protocols

public protocol Marker {}

public protocol Named {
    var name: String { get }
}

public protocol Owner: AnyObject {
    func claim() -> Int
    var owned: Int { get set }
}

public protocol Widget: Named {
    associatedtype Part
    associatedtype Key: Hashable
    init()
    static func make() -> Self
    static var family: String { get }
    func draw() -> Part
    func key() -> Key
    func wait() async
    func check() throws(Fault)
    static func sync() async throws
    var size: Int { get set }
    var lazy: Int { get async }
    subscript(index: Int) -> Int { get set }
}

public protocol Carrier {
    var cargo: Token { get }
    var spare: Token { get set }
}

public protocol Shown {
    func show() -> Int
}

public protocol Detailed: Shown {
    func detail() -> Int
}

public protocol Greeter {
    func greet() -> Int
    func part() -> Int
    func greetLater() async -> Int
}

extension Greeter {
    public func greet() -> Int { 61 }
    public func greetLater() async -> Int { 62 }
}

// MARK: conformances

public struct Disk: Widget, Marker {
    public var name: String { "disk" }
    public var size: Int = 0
    public init() {}
    public static func make() -> Disk { Disk() }
    public static var family: String { "round" }
    public func draw() -> Int { size }
    public func key() -> String { name }
    public func wait() async {}
    public func check() throws(Fault) {}
    public static func sync() async throws {}
    public var lazy: Int { get async { 63 } }
    public subscript(index: Int) -> Int {
        get { size + index }
        set { size = newValue - index }
    }
}

public final class Keeper: Owner, Detailed {
    public var owned: Int = 0
    public init() {}
    public func claim() -> Int { owned }
    public func show() -> Int { 64 }
    public func detail() -> Int { 65 }
}

// Inherits the conformances of its superclass.
open class Station: Shown {
    public init() {}
    open func show() -> Int { 66 }
}

public final class Depot: Station {
    override public func show() -> Int { 67 }
}

public struct Freight: Carrier {
    var held = 0
    public init() {}
    public var cargo: Token { Token(number: held) }
    public var spare: Token {
        get { Token(number: held + 1) }
        set { held = newValue.number }
    }
}

public struct Visitor: Greeter {
    public init() {}
    public func part() -> Int { 68 }
}

public struct Pair<Element>: Greeter {
    public var first: Element
    public var second: Element
    public func part() -> Int { 69 }
    public func greet() -> Int { 70 }
}

public struct Wrap<Element> {
    public var element: Element
}

extension Wrap: Shown where Element: Shown {
    public func show() -> Int { element.show() + 1 }
}

extension Wrap: Detailed where Element: Detailed {
    public func detail() -> Int { element.detail() + 1 }
}

extension Wrap: Equatable where Element: Equatable {}
extension Wrap: Hashable where Element: Hashable {}

public enum Axis: CaseIterable, Hashable {
    case across, down
}

public struct Countdown: Sequence, IteratorProtocol, CustomStringConvertible {
    public var left: Int
    public mutating func next() -> Int? {
        if left == 0 { return nil }
        left -= 1
        return left
    }
    public var description: String { "countdown" }
}

extension Int: @retroactive Identifiable {
    public var id: Int { self }
}
