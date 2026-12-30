// A resilient library: built with library evolution. Compiled only, never run.

open class OpenBase {
    open var title: String { "base" }
    public var identifier: Int = 0
    public init() {}
    open func run() {}
    open func finish(_ code: Int) -> Int { code }
}

open class GenericOpen<Value> {
    public var value: Value?
    public init() {}
    open func refresh() {}
}

public class ClosedBase {
    public var count: Int = 0
    public init() {}
}

@frozen public struct Fixed {
    public var width: Int
    public var height: Int
}

public struct Flexible {
    public var width: Int
    public var label: String
}

@frozen public enum FixedChoice {
    case none
    case some(Int)
}

public enum FlexibleChoice {
    case flexible(Flexible)
    case fixed(Fixed)
    case neither
}

public protocol Plugin {
    associatedtype Output
    func produce() -> Output
    func name() -> String
    func priority() -> Int
    var summary: String { get }
}

extension Plugin {
    public func name() -> String { "plugin" }
    public func priority() -> Int { 0 }
    public var summary: String { "default" }
}

public protocol Sink: AnyObject {
    func accept(_ value: Int)
    func flush()
}

extension Sink {
    public func flush() {}
}

public struct Veiled: Plugin {
    public init() {}
    public func produce() -> some Equatable { 0 }
}

public struct Crate<Item> {
    public var item: Item
    public init(item: Item) { self.item = item }
}

@frozen public struct FixedCrate<Item> {
    public var item: Item
}

public final class Registry<Key: Hashable> {
    public var entries: [Key: Int] = [:]
    public init() {}
}
